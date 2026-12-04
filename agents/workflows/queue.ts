// Queue runner for the agent pipeline (Plan 4b).
//
// Two T3 Code workflows the server hot-loads from T3CODE_WORKFLOWS:
//   - dispatch:      every 5 min, claims ready leads, fans out one explore-lead run each.
//   - explore-lead:  concurrency 3, runs a sandboxed DeepSeek explorer against one lead
//                    in its own worktree and records the reply into the facts store.
//
// Design rulings (see docs/superpowers/plans/2026-12-03-queue-runner.md):
//   R1 both workflows in ONE file so dispatch holds explore-lead's definition handle
//      for start(); a cross-file import would double-register with the folder watcher.
//   R2 worktrees branch off LOCAL "main" (origin is deliberately ~30 commits stale).
//   R3 no agent `returns` schema; the worker emits reply JSON (reply.schema.json) and
//      `facts ingest` validates + maps it, so a malformed reply fails one step, not T3.
//   R4 dispatch claims a fixed batch (= concurrency); `lead claim` is atomic + never
//      re-returns a claimed lead, and start() is keyed by lead id, so no double-starts.
//   R6 shell runs inside a step via execFileSync wrapped in Effect.try (the documented-
//      closest pattern; owner confirms on the live server).
//
// Not type-checked; runs under Node type-stripping (erasable TS only). Never import from
// "effect" — Effect/Schema/Option are injected globals. T3 helpers come off the T3 global.

import { execFileSync } from "node:child_process";
import { dirname } from "node:path";

const { workflow, step, agent, ask, start, every, Tick } = T3;

// FACTS_DB is an absolute path, set by the `T3` make macro for the server process.
// A step fails loudly (below) if it is somehow unset.
const FACTS_DB = process.env.FACTS_DB || "";
// Repo root, from the absolute FACTS_DB (<root>/local/agents/facts.db). The bookkeeping steps
// below (task-add, ingest, lint, close, claim) run AFTER the agent step, whose cwd is the run's
// git worktree: a checkout of main frozen at the commit the run was cut from. facts.py there is
// that frozen copy, so a later fix to the real facts.py would never reach an in-flight run (an
// over-strict ingest validator stayed broken for already-cut runs until this). Pinning these
// execs to the repo root makes them always use the live facts.py, never a stale worktree copy.
const REPO_ROOT = FACTS_DB ? dirname(dirname(dirname(FACTS_DB))) : "";
const BATCH = process.env.DISPATCH_BATCH || "3";
const DAILY_CAP = process.env.AGENTS_DAILY_CAP || "10";
// Floor (USD) the live DeepSeek balance must meet before dispatch claims new work. The
// daily-cap above is spend-accounted and only bites once task costs are recorded; this is
// a hard pre-flight on real money, so an unattended run cannot drain a nearly-empty account.
const MIN_BALANCE = process.env.AGENTS_MIN_BALANCE || "1.0";
// T3 project id the explorer's worktree is cut from (a GUID). Set by the `T3` make
// macro from the id `agents-setup` captured when it registered this repo as a project.
// The agent step starts a fresh thread in this project (`workspace` then shapes the
// worktree); without it T3 fails the step: "An agent step needs a `project` to start
// in, or a `thread` to continue." It is NOT the run's `start()` subject (that links an
// issue/PR/thread/url) — the project lives on the agent() call itself.
const PROJECT = process.env.T3_PROJECT || "";

// facts(...) -> argv for `python3 -I agents/facts/facts.py --db <FACTS_DB> ...`.
const facts = (...args: string[]): string[] => [
  "-I",
  "agents/facts/facts.py",
  "--db",
  FACTS_DB,
  ...args,
];

// exec: run a command, capture stdout as a string, inside an Effect (for use in a step).
// `input` is written to the child's stdin (used for `ingest --reply -`).
const exec = (file: string, args: string[], input?: string) =>
  Effect.try({
    try: () => {
      if (!FACTS_DB) throw new Error("FACTS_DB is not set in the server environment");
      return execFileSync(file, args, {
        encoding: "utf8",
        input,
        maxBuffer: 64 * 1024 * 1024,
        cwd: REPO_ROOT || undefined,
      }) as unknown as string;
    },
    catch: (e) => new Error(`exec ${file} ${args.join(" ")} failed: ${String(e)}`),
  });

// Live DeepSeek balance gate. True when the account is at or above MIN_BALANCE (safe to
// spend). False when it is below the floor OR cannot be read (missing key, network error):
// both mean hold, because the owner tops up on demand and we never spend on an unverified
// balance. check-balance exits 0 (ok), 3 (low) or 1 (cannot determine); only a failure to
// spawn it at all is fatal. Its stderr (the hold reason) flows to the server log.
const balanceOk = () =>
  Effect.try({
    try: () => {
      try {
        execFileSync(
          "python3",
          ["-I", "agents/bin/check-balance", "--min", MIN_BALANCE, "--quiet"],
          { cwd: REPO_ROOT || undefined, encoding: "utf8", stdio: ["ignore", "ignore", "inherit"] },
        );
        return true;
      } catch (e: any) {
        if (typeof e?.status === "number") return false; // 3 low / 1 cannot-determine -> hold
        throw e; // could not spawn the checker at all
      }
    },
    catch: (e) => new Error(`balance gate failed: ${String(e)}`),
  });

// A claimed lead row, as `facts lead claim --json` emits it. All fields listed so the
// payload decodes whether or not T3's schema decode rejects excess keys.
const Lead = Schema.Struct({
  id: Schema.Number,
  title: Schema.String,
  why_interesting: Schema.NullOr(Schema.String),
  cheapest_next_test: Schema.NullOr(Schema.String),
  parent_lead: Schema.NullOr(Schema.Number),
  source_fact: Schema.NullOr(Schema.Number),
  status: Schema.String,
  claimed_by_task: Schema.NullOr(Schema.String),
  priority: Schema.Number,
  hops: Schema.Number,
  created_at: Schema.String,
});

// "T-0007" <- "T-0007\n" (task add prints the new id).
const taskIdOf = (stdout: string): string => stdout.trim().split(/\s+/).pop() || "";

// The explorer's task-specific brief. AGENTS.md + roles/explorer.md load automatically
// as the worker's OpenCode instructions; this adds the lead and the task id.
const buildBrief = (lead: any, taskId: string): string =>
  [
    `You are the explorer. Your task id is ${taskId}.`,
    `Territory: ${lead.title}`,
    lead.why_interesting ? `Why it is interesting: ${lead.why_interesting}` : "",
    lead.cheapest_next_test ? `Cheapest next test: ${lead.cheapest_next_test}` : "",
    "",
    "Before deriving an address, resolve it first: `facts symbol resolve` and `facts search`",
    "-- another task may already have pinned it. A result tagged `[no-evidence]` is a hypothesis,",
    "not a fact: re-derive it or find an independent path before you rely on it. When you record",
    "your own claim without a re-runnable command, give the reasoning and keep confidence `medium`.",
    "Before building a tool, reuse the committed toolbox in src/analysis/ (thumb-disasm,",
    "disasm-xref, allrefs, word-table, pcmt_dump) or `facts tool find`; do not rebuild one that exists.",
    "",
    "Follow AGENTS.md and your role brief. Record every finding, dead end, lead and tool",
    `with the facts CLI under this task id (facts ... --task ${taskId}). When done, print`,
    "your final reply as a single JSON object matching agents/schemas/reply.schema.json.",
  ]
    .filter(Boolean)
    .join("\n");

// Parse the worker reply, tolerating a ```json fence or surrounding prose (the
// same leniency `facts ingest` applies — a model routinely wraps its JSON). Tries
// the text as-is, the first fenced block, then the first {...} span.
const parseReply = (text: string): any => {
  const s = (text || "").trim();
  const cands = [s];
  const fence = s.match(/```[^\n`]*\n([\s\S]*?)```/);
  if (fence) cands.push(fence[1].trim());
  const i = s.indexOf("{");
  const j = s.lastIndexOf("}");
  if (i >= 0 && j > i) cands.push(s.slice(i, j + 1));
  for (const c of cands) {
    try {
      const o = JSON.parse(c);
      if (o && typeof o === "object") return o;
    } catch {
      // try the next candidate
    }
  }
  return null;
};

// reply.question is a nullable string; return it when present so we can ask a human.
const questionOf = (replyText: string): string | null => {
  const q = parseReply(replyText)?.question;
  return typeof q === "string" && q.length > 0 ? q : null;
};

const ingestArgs = (taskId: string): string[] =>
  facts(
    "ingest",
    "--task",
    taskId,
    "--role",
    "explorer",
    "--provider",
    "opencode",
    "--model",
    "deepseek-flash",
    "--reply",
    "-",
  );

// agent() returns the spawned thread as an object; its string id is `threadId` (the live run's
// step metadata records the same `threadId`). Earlier code passed `out.thread` — the object —
// straight to the CLI, which stringified it to "[object Object]" in the facts store; normalize
// to the id string here, tolerating a plain string or an object carrying `id`.
const threadIdOf = (out: any): string => {
  const t = out?.thread;
  if (typeof t === "string" && t) return t;
  // T3 has moved the id between fields across versions; take the first string one we find.
  for (const cand of [out?.threadId, t?.threadId, t?.id, out?.thread_id]) {
    if (typeof cand === "string" && cand) return cand;
  }
  // Last resort: the id is shaped `workflow:<hex>` (as `thread list` prints it). Pull the
  // first such string from anywhere in the return, so a renamed field still records an id
  // instead of the empty string or a stringified "[object Object]".
  try {
    const m = JSON.stringify(out).match(/workflow:[0-9a-f]{16,}/);
    if (m) return m[0];
  } catch {
    // out not serialisable -- fall through to empty
  }
  return "";
};

export const exploreLead = workflow(
  "explore-lead",
  {
    version: 1,
    payload: Lead,
    concurrency: 3,
    asks: { worker: "Worker question" },
  },
  Effect.fn(function* (lead: any, run: any) {
    const taskOut = yield* step(
      "task-add",
      { returns: Schema.String },
      exec(
        "python3",
        facts(
          "task",
          "add",
          "--kind",
          "explore",
          "--role",
          "explorer",
          "--provider",
          "opencode",
          "--model",
          "deepseek-flash",
          "--title",
          lead.title,
          "--why",
          lead.why_interesting || lead.title,
          "--territory",
          String(lead.id),
        ),
      ),
    );
    const taskId = taskIdOf(taskOut);

    const out = yield* agent("explore", {
      project: PROJECT,
      brief: buildBrief(lead, taskId),
      model: { instanceId: "opencode", model: "deepseek/deepseek-flash" },
      workspace: { type: "worktree", baseRef: "main" },
      timeout: "2 hours",
    });

    yield* step(
      "set-thread",
      { returns: Schema.String },
      exec("python3", facts("task", "update", taskId, "--thread", threadIdOf(out))),
    );

    // Validates the whole reply and maps it; a malformed reply fails here (nothing lands).
    yield* step(
      "ingest",
      { returns: Schema.String },
      exec("python3", ingestArgs(taskId), out.value),
    );

    // Non-fatal: lint reports, never blocks the run.
    yield* step.try(
      "lint",
      { returns: Schema.String },
      exec("python3", facts("lint", "--task", taskId)),
    );

    // The worker's `question` (if any) was already recorded as a `question` fact by the
    // ingest step above, so the manager sees it via `facts triage` and re-dispatches with
    // the answer. A live in-run ask()/explore-cont hop was removed: it failed every run that
    // asked — the injected T3 `ask` maps over options this open-ended question cannot supply.

    yield* step(
      "close",
      { returns: Schema.String },
      exec("python3", facts("lead", "close", String(lead.id), "--status", "done")),
    );
  }),
);

export const dispatch = workflow(
  "dispatch",
  {
    version: 1,
    payload: Tick,
    triggers: [every("5 minutes")],
    concurrency: 1,
  },
  Effect.fn(function* (_tick: any, run: any) {
    // Pre-flight: do not claim or start anything while the DeepSeek balance is below the
    // floor (or unreadable). The run ends cleanly and the next 5-minute tick retries.
    const funded = yield* step("balance", { returns: Schema.Boolean }, balanceOk());
    if (!funded) return;

    const claimed = yield* step(
      "claim",
      { returns: Schema.String },
      exec(
        "python3",
        facts("lead", "claim", "--limit", BATCH, "--daily-cap", DAILY_CAP, "--json"),
      ),
    );

    let leads: any[] = [];
    try {
      leads = JSON.parse(claimed || "[]");
    } catch {
      leads = [];
    }

    for (const lead of leads) {
      // start() is a step/onEnd primitive -> call it inside a step. Keyed by lead id,
      // so the same lead never starts twice; fire-and-forget, concurrency throttles.
      yield* step(
        `start-${lead.id}`,
        { returns: Schema.String },
        Effect.gen(function* () {
          const r = yield* start(exploreLead, lead, { key: String(lead.id) });
          return r.runId;
        }),
      );
    }
  }),
);
