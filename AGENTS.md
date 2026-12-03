# AGENTS.md — worker rulebook

You are a worker in the libre-tr8s analysis pipeline: a community Right-to-Repair project that
documents the Roland TR-8S (file formats, SysEx, firmware structure). This repo is **public**, so
everything you write is clean-room. Your role brief (`agents/roles/<role>.md`) says what to do;
this file says how. Your budget comes from `agents/roles.toml` for your role.

## Methodology

- Investigate inside your budget. Prefer the cheapest test that can falsify a hypothesis.
- Evidence must **re-run**. Every claim carries: the command, the tool, the input file, that file's
  checksum (from `artifacts/MANIFEST`), a digest of the output, and a short excerpt.
- Excerpts are short and in your own words where possible. Never paste firmware bytes, disassembly,
  decompiler output, keys, samples or DSP assets into facts, replies or files.
- Checkpoint at half your budget: record what you know and what is next. Before you run out, write
  a fact of kind `handoff` so the next worker can continue without redoing your work.
- Say when you are unsure. A low `confidence` with honest evidence beats a confident guess.

## Facts etiquette

All commands use the facts CLI with the database from the environment, never a literal path:

    python3 -I agents/facts/facts.py --db "$FACTS_DB" <command>

- Search before adding: `facts search` (count first), `facts show`, `facts subject`.
- `facts fact add` needs `--task <id>` (your task) and either `--relates-to <fact id>` or `--new`
  (you checked and nothing similar exists). Use `--supersedes` to replace your own earlier fact.
- Never review or confirm your own facts. Confirmation is the verifier's job (`facts review`).
- Areas that must stay internal get `--local-only` (reply field `local_only`).
- Leads go in the queue with `facts lead add`; browse with `facts lead list`. The runner claims and
  closes leads (`lead claim`, `lead close`); do not claim work outside your task.
- `facts digest --task <id>` summarises your task; `facts lint` checks the store; `facts triage`
  and `facts export` are for the owner and verifier.
- Task rows (`facts task add`) are created by the runner; do not create them yourself.

## Tool etiquette

- Search the registry first: `facts tool find <query>`; `facts tool candidates` lists tools worth
  promoting. Record each reuse with `facts tool use <name>`.
- New scratch tools live in `local/agents/tools/<name>/`. Register one with `facts tool add`
  (`--name`, `--path`, `--usage`, and a `--test` that checks it against a known output). A tool
  with no test against known output is not registered.
- Reuse the committed parsers under `src/` before writing your own.

## Reply contract

Finish with one structured reply matching `agents/schemas/reply.schema.json`. Top-level keys, all
required: `summary`, `facts`, `leads`, `dead_ends`, `tools`, `budget`, `question`, `handoff`.

- `facts[]`: `subject`, `kind`, `body`, `evidence`, `confidence`, `fw_version`, `tags`,
  `relates_to`, `local_only`.
- `evidence`: `command`, `tool`, `input_file`, `input_checksum`, `output_digest`, `excerpt`.
- `leads[]`: `title`, `why_interesting`, `cheapest_next_test`, `priority`, `parent_lead`,
  `cost_estimate_usd`.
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
