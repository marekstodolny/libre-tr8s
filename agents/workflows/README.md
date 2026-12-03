# agents/workflows — the queue runner (Plan 4b)

T3 Code loads every `.ts` here (via `T3CODE_WORKFLOWS`, set by the `T3` macro in
`agents/agents.mk`) and hot-reloads valid edits. One file, `queue.ts`, defines both
workflows; they are the runner for the `leads` work queue in the facts store.

## The two workflows

**`dispatch`** — trigger `every("5 minutes")`, `concurrency: 1`.
One step claims up to `DISPATCH_BATCH` (default 3) ready leads with
`facts lead claim --daily-cap <cap> --json` (the claim is atomic and never re-returns a
claimed lead; the cap gate stops it once today's recorded spend reaches the limit). For
each claimed lead it `start`s one `explore-lead` run, keyed by the lead id, so the same
lead never starts twice.

**`explore-lead`** — started by `dispatch`, `concurrency: 3`.
Payload = the claimed-lead row. Steps: create a task row (`facts task add`) → run a
sandboxed DeepSeek explorer (`agent`, instance `opencode`, model `deepseek/deepseek-flash`,
in a fresh worktree off local `main`, 2-hour cap) → record the thread id → `facts ingest`
the reply (validated + mapped; a malformed reply fails this step and nothing lands) →
`facts lint` (non-fatal) → if the reply carries a `question`, `ask` a human and feed the
answer back to the same thread → `facts lead close … --status done`.

## Why one file

`dispatch` passes `explore-lead`'s *definition handle* to `start(...)`. Splitting them
into two files would make the folder watcher load `explore-lead.ts` AND re-run its
`workflow(...)` on import → a duplicate `(name, version)` registration. See R1 in the plan.

## Env the server passes in (from the `T3` macro)

- `FACTS_DB` — absolute path to the shared `local/agents/facts.db`.
- `AGENTS_DAILY_CAP` — from `roles.toml` `[defaults] daily_spend_cap_usd` (facts.py never
  reads `roles.toml`; the cap arrives as a CLI flag).
- `DISPATCH_BATCH` — leads claimed per tick.

The sandboxed worker gets `FACTS_DB` from the `opencode-worker` wrapper, which derives the
**main** checkout's path from its own location — so every ephemeral worktree writes the one
shared store.

## Offline checks

`make agents-queue-check` (or `sh agents/tests/test_queue_offline.sh`): validates the
workflow is erasable TypeScript + valid ESM, pins its shape, and exercises every facts-CLI
string it emits end to end on a scratch DB. No server, no provider, no spend.

## Owner-run live checklist (only a live run can confirm these)

1. `make agents-setup && make agents-up`; `t3 workflow list` shows `dispatch` + `explore-lead`, no load warning.
2. Seed a ready lead (`make agents-run ARGS="--title '…' --why '…'"`); within 5 min (or `make agents-explore`) a `dispatch` run claims it and starts one `explore-lead`.
3. The `agent` step spawns the sandboxed worker in a worktree off local `main`, resolves `deepseek/deepseek-flash`, auto-reads `DEEPSEEK_API_KEY`, and REA loads under the sandbox (snapshot/temp dirs may need a carve-out).
4. The worker's facts CLI writes the shared `local/agents/facts.db`; `ingest` lands the reply (rows created, lead closed, task has a thread id).
5. `start(def, payload, {key})` fan-out and `exec`-in-`step` behave; same key does not double-start.
6. `ask` → `t3 workflow questions` → `t3 workflow signal` round-trips a worker question.
7. Set T3 worktree/`t3/…` branch cleanup (a `worktreeCleanup` setting or a cleanup step), and wire the per-run token/cost source (OpenCode session store or T3 usage) into `facts task update --cost`.
