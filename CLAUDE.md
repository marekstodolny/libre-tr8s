# libre-tr8s — orientation

Community, owner-run Right-to-Repair project for the Roland TR-8S: independent documentation and
tools. **Bring Your Own Firmware** — no Roland firmware, samples, or code lives here.

This file only points; read the current files for truth. Don't trust a summary over the source.

## Read first

- **`QUICKSTART.md`** — the first steps and setup a user should do (get the BYO artifacts, verify
  checksums, `make products`, the application image, find something to work on). At the start of a
  session check where the user is (`make artifacts-check`, `make products`) and run the steps marked
  *Agent: run*; it also says what must stay out of the repo.
- **`PUBLISHING-POLICY.md`** — what may / must not be published. This repo is **public** (GitHub
  Pages), so everything is clean-room. The `publishing-guard` pre-commit hook enforces it — don't
  bypass it.

## Where things are

- **`docs/`** — the documentation (and the published site). Start at `docs/index.md` for the map.
  - `docs/concepts/` — how the device is shaped. `docs/analysis/` — formats and firmware internals.
  - **`docs/analysis/open-questions.md`** — resolved vs. still-open items; check here before
    re-deriving something or asserting a disputed fact.
- **`.claude/skills/`** — project skills: `publishing-guard` (clean-room check) and
  `docs-contributing` (how docs are structured, front matter, previewing), and
  `kernel-reference` (capped lookups in the T-Kernel/µT-Kernel specs, man pages and source). Use them.
- **`artifacts/`** — gitignored BYO files (+ committed `MANIFEST` of checksums); `make artifacts-check|list|add`. Use the `artifacts` skill.
- **`Makefile`** — `make docs` previews the site at http://localhost:4000; `make docs-stop`.

## Local instructions

Personal or machine-specific instructions (for example, where your sibling source repos live)
belong in **`CLAUDE.local.md`** at the repo root. It is gitignored and never committed; Claude
Code loads it automatically when present. Keep anything private to your machine there.

## Conventions

- Commit as the repository owner; **no AI/assistant attribution or co-author lines**.
- The guard blocks firmware/decompiler-output/samples/keys from commits — keep it that way.
- When facts here and in `docs/` disagree, the files win — go read them.
