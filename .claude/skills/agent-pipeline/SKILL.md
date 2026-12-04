---
name: agent-pipeline
description: Use when running, driving, verifying, or triaging the libre-tr8s agent analysis pipeline — the DeepSeek explorer queue, the facts store, worker findings, leads, questions, tool graduation, or the smoke-test eval. Covers Claude's role as manager (plan, verify, route), the cheapest-first verification layers and model escalation, dispatching verifier subagents, answering worker questions, and graduating tools into src/analysis/.
---

# Agent pipeline — Claude's playbook

You are the **manager**: you plan investigations, re-rank leads, verify the facts that matter, and
decide what reaches `docs/`. You do **not** do bulk analysis or read worker logs — DeepSeek explorers
do the open-ended work; you spend scarce quota on judgement only. The design is
`docs/superpowers/specs/2026-12-03-agent-pipeline-design.md`; the store is `agents/facts/` (CLI only).

`FACTS := python3 -I agents/facts/facts.py --db local/agents/facts.db` in these notes.

## Daily loop

1. `make agents-up` (owner starts it; loopback, tracking off). Workers run sandboxed; nothing you do
   here commits or pushes.
2. `$FACTS triage` — one screen: open questions, top proposed leads, facts needing checks, spend
   today. This is your dashboard.
3. **Re-rank the leads.** This is your main act. `$FACTS lead list --status proposed` (or `--open`).
   Promote the cheap, high-information ones to `ready` (`$FACTS lead add … --status ready`, or set a
   proposed lead ready). The auto-ready rule already promotes follow-ups within 2 hops of a ready
   lead at priority ≥ 3 (`roles.toml [auto_ready]`); you triage the rest.
4. Seed new investigations: `make agents-run ARGS="--title '<territory question>' --why '<why>'"`,
   or `$FACTS lead add --title … --test '<cheapest next test>' --priority N --status ready`. A good
   brief is a territory and the cheapest next test — never the answer.
5. **Promote reused tools (each session).** `make agents-graduate-candidates` lists every reused
   scratch tool and its status (`promotable` / `no-test` / `source-missing` / `graduated`). This is
   the back-merge step of the tool lifecycle: review each `promotable` one and graduate the worth-it
   ones (see below). Skip it and workers keep rebuilding the same tool in fresh worktrees.

## Writing investigations and tasks

- **Explorer** (`deepseek-flash`): a territory (e.g. one roadmap item from `open-questions.md`), a
  budget from `roles.toml`, deliverable = map + ranked leads + dead ends + tools. It may follow its
  own top lead up to 2 hops; the rest become leads.
- **Analyst** (`deepseek-flash`): one narrow question, one answer with re-runnable evidence.
- Keep the worker's reply contract in mind (`agents/schemas/reply.schema.json`); the runner ingests
  it automatically.

## Verification — cheapest first (spec §11)

Most exploration output stays `unreviewed`. Spend a check only on a fact that is **about to reach
docs**, is **contradicted**, or that **many others rely on**.

1. **`$FACTS lint`** — free, mechanical (schema, evidence present, addresses within file bounds). Run
   it first; it is also run per task by the queue.
2. **Cross-check** — a `crosscheck` worker (`deepseek/deepseek-v4-pro`) re-derives the claim **blind**:
   it gets the subject, never the conclusion. (Convention in v1 until the runner withholds the body —
   when you dispatch one by hand, give it the subject and the evidence inputs, not the finding.)
3. **Claude subagent** — only for the facts above. Dispatch a verifier with **minimal context**: the
   cited facts, the evidence command, and the one question. It re-runs the evidence command; REA use
   is capped at ~10 calls per check. **Never** hand it thread logs or the whole store — read only
   `$FACTS digest --task T`, the cited facts, and the evidence command.

**Model ladder (owner):** Sonnet 5.5 by default → scoped Opus 5.5 when crucial/hard/wrong-before →
narrowly scoped Fable 5.2 (one claim, minimum evidence, one question) → if still unresolved, escalate
to the owner for manual review. Minimal context throughout, to conserve quota and keep checks fast.

**Recording a verdict:** `$FACTS review --fact <id> --verdict confirmed|refuted|unclear --note '…'`.
`confirmed` is accepted only from the verifier role and never on a fact by its own author.

## Answering worker questions

A paused explore run surfaces a question: `$T3 workflow questions` (where `$T3` is the `make`
preset's `t3`). Answer with `$T3 workflow signal '{"choice":"…"}' --run <run> --wait worker`. Capture
the answer as an `answer` fact so the record is durable.

## Graduating a tool into the repo (spec §10)

This is the one-way valve of the tool lifecycle: workers reuse first and build only the gap (see
`AGENTS.md` “Tool etiquette”); you back-merge the scratch tools that earned it. Promotion is
**manual, every session** — a human-reviewed gate, because `src/analysis/` is the public, committed
shelf.

`make agents-graduate-candidates` is the dashboard. For each tool it shows `promotable` (≥ 2 uses,
test present, not yet in `src/`), `no-test` (reused but no known-output test — not graduatable until
the next worker adds one), `source-missing` (its worktree was pruned; re-register from a live copy or
drop it), or `graduated`.

For each `promotable` tool worth keeping:

1. Review its source and test yourself (Sonnet is fine). No firmware excerpts, no `FUN_`/`DAT_`
   dumps, no address tables — tools only, conclusions in your own words.
2. `make agents-graduate TOOL=<name>` — it re-checks the candidate, copies the tool to
   `src/analysis/<name>/` (excluding `__pycache__`), runs the publishing guard on the staged files,
   and runs the recorded test **against the graduated copy** (the tool's registered path rewritten to
   the staged one — so a tool that only resolves its siblings from the scratch layout fails here,
   before the move). It **refuses** (and stages nothing) on a non-candidate, missing source, a guard
   finding, a failing test, or an existing destination. The source directory comes from the
   registered path, so a tool whose folder name differs from its tool name graduates too.
3. Review the result and **commit it yourself** — the helper never commits. The pre-commit guard is
   the real gate.

A tool that fails the graduated-copy test usually hardcodes `..` from its scratch depth: fix it to
walk up to the repo root (by the `Makefile` marker) in `local/`, re-test, then graduate.

## Updating the docs

There is no writer in v1. When a fact is confirmed and belongs in the record, update
`docs/analysis/open-questions.md` (or the relevant doc) **by hand, in clean-room words**. Never copy
evidence excerpts, raw hex, disassembly, or anything tagged `local_only` into `docs/` — the
`publishing-guard` and the `docs-contributing` skill govern this.

## The smoke-test eval

`make agents-eval-check` (offline) validates the known-answer cases and the scorer. `make agents-smoke`
(owner-run) seeds the eval territories against the live stack; after the runs, `python3
agents/eval/run_eval.py score --db <eval.db>` reports how many known answers the pipeline rediscovered.
Run it after a model or tool update to catch regressions. See `agents/eval/README.md`.

## Anti-goals (do not)

- Do not read worker logs or dumps in bulk; read `digest` + cited facts + the evidence command.
- Do not let raw binary excerpts, addresses, or `local_only` notes reach `docs/` or a commit.
- Do not reference untracked local files in pipeline prompts.
- Do not pass the owner's identity, email, or machine paths to a worker or any external service.
- Do not mark a fact confirmed without re-run evidence, or confirm your own authored fact.
- Do not commit, push, or touch hardware on the owner's behalf.
