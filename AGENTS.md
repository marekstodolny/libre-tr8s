# AGENTS.md — worker rulebook

You are a worker in the libre-tr8s analysis pipeline: a community Right-to-Repair project that
documents the Roland TR-8S (file formats, SysEx, firmware structure). This repo is **public**, so
everything you write is clean-room. Your role brief (`agents/roles/<role>.md`) says what to do;
this file says how. Your budget comes from `agents/roles.toml` for your role.

## Methodology

- Investigate inside your budget. Prefer the cheapest test that can falsify a hypothesis.
- Evidence must **re-run**. Every claim carries: the command, the tool, the input file, that file's
  checksum (from `artifacts/MANIFEST`), a digest of the output, and a short excerpt.
- **No evidence, then no "high".** If a claim genuinely cannot carry a re-runnable command (it is a
  judgement from reading, not a measurement), it is a hypothesis, not a result: state the reasoning
  that led to it (in `note` or the body), keep `confidence` at most `medium`, and say what test would
  confirm it. A claim with neither evidence nor reasoning is a bare guess — do not record it. When you
  read someone else's evidence-less claim (`facts search` / `facts symbol resolve` flags it), treat it
  the same way: re-derive it, or find an independent path to it, before you build on it.
- Make the output digest mechanical: `output_digest` is `sha256:<hex>` of the command's exact
  stdout, so the check reproduces by re-running the command and hashing — not a prose summary.
- Excerpts are short and in your own words where possible. Never paste firmware bytes, disassembly,
  decompiler output, keys, samples or DSP assets into facts, replies or files.
- Checkpoint at half your budget: record what you know and what is next. Before you run out, write
  a fact of kind `handoff` so the next worker can continue without redoing your work.
- Say when you are unsure. A low `confidence` with honest evidence beats a confident guess.

## Disassembly discipline

Guesses about addresses and registers are the easiest way to be confidently wrong. When you read
firmware code:

- **Pin the architecture.** Disassemble the main-CPU image with `src/analysis/thumb-disasm` (it
  fixes the `thumbv7` triple). Never trust a tool's auto-detected architecture: a Thumb image
  decoded as ARM is silent garbage, not an error.
- **Enumerate before you summarise.** List every instruction in the window first. Do not write "does
  only X" until you have scanned the whole range — dropped setup instructions hide what actually
  runs, and an incomplete list reads as a complete one.
- **Name registers exactly.** Give every memory-mapped access its exact address and identify the
  register from the core's documented map (for the main CPU, the ARMv7-M system block). If you
  cannot pin the register, say so — do not label it from the rough area.
- **Flag, don't invent.** Mark any address or byte range you could not decode, rather than assign it
  a meaning you did not verify.

## Facts etiquette

All commands use the facts CLI with the database from the environment, never a literal path:

    python3 -I agents/facts/facts.py --db "$FACTS_DB" <command>

- Search before adding: `facts search` (count first), `facts show`, `facts subject`.
- `facts fact add` needs `--task <id>` (your task), `--subject`, `--body`, `--role` (your role), and
  either `--relates-to <fact id>` or `--new` (you checked and nothing similar exists).
  Your real deliverable is the structured reply (the runner maps `facts[]` onto `fact add`); call
  `fact add` yourself only to record a fact mid-investigation, with the full flag set above. Use `--supersedes` to replace your own earlier fact.
- Never review or confirm your own facts. Confirmation is the verifier's job (`facts review`).
- Areas that must stay internal get `--local-only` (reply field `local_only`).
- Leads go in the queue with `facts lead add`; browse with `facts lead list`. The runner claims and
  closes leads (`lead claim`, `lead close`); do not claim work outside your task.
- `facts digest --task <id>` summarises your task; `facts lint` checks the store; `facts triage`
  and `facts export` are for the owner and verifier.
- Task rows (`facts task add`) are created by the runner; do not create them yourself.

## Symbols (address → meaning)

When you pin what an address is, record it so the next worker does not re-derive it:

    python3 -I agents/facts/facts.py --db "$FACTS_DB" symbol observe \
      --fw "<fw>" --addr 0x60000000 --name reset_entry --kind func \
      --purpose "first executed code; sets up the core then branches to the reset handler" \
      --role <your role>

- The store is append-only and non-unique: your claim is one observation, never an overwrite. If
  you disagree with an existing name, observe your own — disagreement is kept on purpose, and the
  current answer is the consensus of all observations.
- Before re-deriving an address, resolve it: `facts symbol resolve` gives the consensus name per
  address (and flags a contested one, and one whose consensus has `[no-evidence]`); `facts symbol
  list` shows the raw claims.
- **Give a basis for every observation.** Attach `--evidence` (the command/digest you derived it
  from) or, when it is a reasoning call, a `--note` saying how you concluded it. An observation with
  neither is lint-flagged and shows as `[no-evidence]` on resolve — a name agreed by many claims but
  backed by none is a shared guess. Do not raise `--confidence` to `high` without evidence.
- `--kind` is one of func, mmio, data, veneer, string, const, other. Give the exact address and name
  it from the register/map, not the rough area (see Disassembly discipline).

## Tool etiquette

Tools live on two shelves and flow one way — from the scratch drawer up to the committed toolbox.
Share first, build only the gap, write it to survive promotion.

- **Reuse before you build.** Check, in order: the committed toolbox in `src/analysis/`
  (`thumb-disasm`, `disasm-xref`, `allrefs`, `word-table`, `pcmt_dump` — see
  `src/analysis/README.md`) and the committed parsers under `src/`; then the scratch registry —
  `facts tool find <query>` and `facts tool candidates`. Record each reuse with
  `facts tool use <name>`. A near-duplicate of a tool that already exists wastes budget: extend or
  reuse the one that is there.
- **Build only the missing piece**, in `local/agents/tools/<name>/`. Register it with
  `facts tool add` (`--name`, `--path`, `--usage`, and `--test`, a command that checks it against a
  *known output*). `--test` is optional in the CLI but pipeline policy: a tool with no test against
  known output is not registered.
- **Write it to outlive the drawer.** Resolve the repo root by walking up to a committed marker
  (e.g. the `Makefile`), not by counting `..` from your scratch depth, and reach committed siblings
  under `src/analysis/` — so the tool still runs unchanged if it is later moved into `src/analysis/`.
- **Promotion is the manager's call, not yours.** A tool reused by ≥ 2 tasks with a passing test
  becomes a graduation candidate; the manager reviews and promotes the worth-it ones. You never move
  a tool into `src/` — you make it reusable and let `facts tool use` show it earned the promotion.

## Reply contract

Finish with one structured reply matching `agents/schemas/reply.schema.json`. Always emit these top-level
keys: `summary`, `facts`, `leads`, `dead_ends`, `tools`, `budget`, `question`, `handoff`.
`question` and `handoff` may be null.

- `facts[]`: `subject`, `kind`, `body`, `evidence`, `confidence`, `fw_version`, `tags`,
  `relates_to`, `local_only`.
- `evidence`: `command`, `tool`, `input_file`, `input_checksum`, `output_digest`, `excerpt`.
- `leads[]`: `title`, `why_interesting`, `cheapest_next_test`, `priority`, `parent_lead`,
  `cost_estimate_usd`.
- `tools[]`: `name`, `path`, `usage`, `test_cmd`.
- `budget`: `turns_used`, `status`.
- `dead_ends`: what you tried that went nowhere, so nobody retries it. `question`: something only
  the owner can answer, or empty. `handoff`: what to do next, or empty.

Open `agents/schemas/reply.schema.json` for the exact types and enums; it is the source of truth.

## Boundaries

- No `git commit`, no push, no branch changes. Leave edits in the worktree; the runner collects them.
- No hardware access and no network beyond your model provider.
- Do not touch `artifacts/` contents, keys, or anything under `local/` other than
  `local/agents/tools/`.
- Follow `PUBLISHING-POLICY.md`: when in doubt, describe behaviour in words and mark it `local_only`.
