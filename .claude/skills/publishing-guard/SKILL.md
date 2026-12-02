---
name: publishing-guard
description: Use before committing, merging, pushing, or otherwise publishing anything in the libre-tr8s repo. Confirms the change does not break PUBLISHING-POLICY.md — no Roland firmware/update images, no decompiler/disassembler dumps, no sound samples or DSP assets, no manufacturer keys or protection-circumvention material. Run it whenever staged changes are about to leave a private working tree.
---

# publishing-guard

libre-tr8s must contain only our own work and clean-room documentation — never Roland's
intellectual property. This skill confirms a change stays inside `PUBLISHING-POLICY.md` before
it is committed or merged. It never loosens the policy; a HARD finding is a stop.

## When to run

Before any `git commit`, `git merge`, `git push`, PR, or release in `libre-tr8s`. Also whenever
the user asks to "publish", "commit", "push", or "share" repo content, or adds files that might
carry firmware, decompiled code, samples, or keys.

## Procedure

1. **Run the scanner** on what is about to be published:
   ```sh
   python3 .claude/skills/publishing-guard/check.py
   ```
   (no args = staged files). For a specific set, pass paths; for a full audit, `--all`.

2. **Interpret the exit code / findings:**
   - **clean (exit 0)** — proceed with the commit/merge.
   - **HARD (exit 2)** — a clear violation: firmware/update image, a private key, a sound
     sample/asset, or an unexplained binary blob. **Do not commit.** Tell the user exactly which
     file and why, and have it removed (and added to `.gitignore` if a type slipped through).
     Never override a HARD finding. If the user insists, refuse and point to
     `PUBLISHING-POLICY.md`.
   - **REVIEW (exit 1)** — gray zone: likely decompiler output, a large verbatim disassembly
     block, or a bulk hex dump. Show the user the offending file and lines and ask them to
     confirm the content is **clean-room / their own words / a minimal diff**, not a republished
     chunk of Roland's code. Only after an explicit human confirmation proceed — re-run with
     `PUBLISHING_GUARD_ACK=1` set (that env var is the conscious override, for REVIEW only).

3. **State the verdict plainly** before doing the commit: what was scanned, and clean / blocked /
   acknowledged-with-reason. Don't claim "clean" without having run the scanner.

## What it checks (and its limits)

Anything staged under `artifacts/` other than `MANIFEST` and `README.md` (HARD);
forbidden file types and firmware filename patterns; unexplained binary blobs; PEM private keys;
dense decompiler tokens (`FUN_`/`DAT_`/`undefined`/…); long runs of raw disassembly lines; and
bulk raw-hex dumps. It is a heuristic — it can miss things and can false-positive. It does not
replace reading `PUBLISHING-POLICY.md` or, for real edge cases, a lawyer. Human judgment owns the
REVIEW tier; the scanner owns the mechanical HARD tier.

## Make it automatic

Install the git pre-commit hook so the check runs on every commit without being asked:

```sh
.claude/skills/publishing-guard/install-hook.sh
```

The hook blocks on HARD findings and on REVIEW findings unless `PUBLISHING_GUARD_ACK=1` is set
for that commit.
