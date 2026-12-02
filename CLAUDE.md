# libre-tr8s — orientation

Community, owner-run Right-to-Repair project for the Roland TR-8S: independent documentation and
tools. **Bring Your Own Firmware** — no Roland firmware, samples, or code lives here.

This file only points; read the current files for truth. Don't trust a summary over the source.

## Read first

- **`PUBLISHING-POLICY.md`** — what may / must not be published. This repo is **public** (GitHub
  Pages), so everything is clean-room. The `publishing-guard` pre-commit hook enforces it — don't
  bypass it.

## Where things are

- **`docs/`** — the documentation (and the published site). Start at `docs/index.md` for the map.
  - `docs/concepts/` — how the device is shaped. `docs/analysis/` — formats and firmware internals.
  - **`docs/analysis/open-questions.md`** — resolved vs. still-open items; check here before
    re-deriving something or asserting a disputed fact.
- **`.claude/skills/`** — project skills: `publishing-guard` (clean-room check) and
  `docs-contributing` (how docs are structured, front matter, previewing). Use them.
- **`artifacts/`** — gitignored BYO files (+ committed `MANIFEST` of checksums); `make artifacts-check|list|add`. Use the `artifacts` skill.
- **`Makefile`** — `make docs` previews the site at http://localhost:4000; `make docs-stop`.

## Deeper source material (not in this repo)

The raw, evidence-heavy reverse-engineering notes and the emulator live in **sibling repos under
`~/apps/roland/`** (e.g. `tr8s/`, `tr8s-team-update/`). Treat those as the source; this repo is
the distilled, clean-room public face. Pull facts from there, re-check against `docs/`, and never
copy firmware disassembly, dumps, keys, or samples into this public repo.

## Conventions

- Commit as the repository owner; **no AI/assistant attribution or co-author lines**.
- The guard blocks firmware/decompiler-output/samples/keys from commits — keep it that way.
- When facts here and in `docs/` disagree, the files win — go read them.
