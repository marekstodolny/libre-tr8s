# agents/eval — smoke-test eval (Plan 5, spec §13)

Known-answer investigations that prove the pipeline works end to end and catch regressions
after a model or tool update. **Not** for tuning model choice.

## The cases

`cases.toml` holds 3–5 cases, each drawn from a **resolved** item in
`docs/analysis/open-questions.md`. A case is:

- `id` — short slug.
- `territory` — the question to investigate, the question **only** (never the answer).
- `subject` — the facts subject the answer would carry (documentation; scoring does not require it).
- `assert_any` — keywords; a correct finding's body contains at least one.
- `hide_docs` — docs whose presence would hand the explorer the answer; remove them from the
  worker's tree before a live run.

## Offline (no server, no spend)

- `make agents-eval-check` — validate every case (fields present, `hide_docs` exist) and self-test
  the scorer, then run the unit tests (`agents/eval/tests/`).
- `python3 agents/eval/run_eval.py score --db <facts.db>` — measure how many known answers appear
  in a facts db. A missing db, an empty db, or no matching fact all score **FAIL** (never a vacuous
  pass). Exit is non-zero unless every case passes.

## Owner-run (live stack, spends DeepSeek API)

- `make agents-smoke` → `run_eval.py run` — refuses unless a T3 server answers on the pipeline port,
  then seeds each territory as a ready lead in a scratch eval db. Removing each case's `hide_docs`
  from the worker baseRef is a manual step. After the runs finish, score:
  `python3 agents/eval/run_eval.py score --db local/agents/eval.db`.

## Adding a case

Pick a resolved item whose answer is a short, checkable phrase. Write the `territory` as the
question alone, list the docs that state the answer in `hide_docs`, and choose `assert_any`
keywords only a correct finding would use (an address like `0x5FB8`, a term like `crc`/`count`).
Keep the answer out of the territory text.
