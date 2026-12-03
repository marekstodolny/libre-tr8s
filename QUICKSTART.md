# Quickstart

Four steps, in order. No hardware needed; the unit comes later, after the
[safety guide](docs/guides/safety-and-recovery.md).

> **Agent:** at the start of a session, run `make artifacts-check` and `make products`, tell the user
> which step they are on, and run the commands marked **Agent: run**. When a step needs the user
> (a download, a licence click-through, a private file), say exactly what and wait. Never fetch
> files with spoofed headers or around a registration wall, and keep anything sensitive out of the
> repo (step 3).

## 0. Tools

`make`, `python3` 3.9+, `unzip`, `tar`, `mandoc` or `man`, `cargo`; Docker only for the docs preview.
**Agent: run** `make test-public` once. It needs none of Roland's files.

## 1. Get the artifacts

The repo ships no Roland or TRON files. You collect them into `artifacts/` (gitignored). Each one is
listed in `artifacts/MANIFEST` with a checksum and its source, and described in the
[artifact catalog](docs/guides/artifact-catalog.md).

- The only **essential** file is the v3.00 update file (`tr8s_sys_v300`); the rest are optional.
- **Find them online:** Roland's support pages for update files, manuals and drivers; the TRON Forum
  for the kernel package and specifications (registration needed, which only you can do). The
  manifest `info` field gives each source.
- **Ask around** for versions no longer listed. A copy from anyone is fine; the checksum decides.

**Agent: run** `make artifacts-list`, then say which files are missing and where to get them.

## 2. Verify and build

```sh
make artifacts-check    # checksums against the manifest
make products           # readable text and trees from what you have
```

`make products` ends with **NOT BUILT** (a source is missing) and **FAILED** (a recipe broke, often
a missing tool). Re-run it after adding files. See
[bring your own files](docs/guides/bring-your-own-files.md#build-the-derived-products).
**Agent: run** both and report those two sections in plain words.

## 3. The application image

The analysis and emulator work on the **decrypted application image**. This project neither provides
it nor describes how to make one: it is protected, and the repo stays on the documentation side of
that line ([`PUBLISHING-POLICY.md`](PUBLISHING-POLICY.md),
[firmware image and encryption](docs/concepts/firmware-image-and-encryption.md)). Owners get it by
common knowledge in the wider community; whether you do is your decision, under your own law.

Expected result: `artifacts/out/tr8s_sys_v300/app.arm.bin` (product `tr8s_sys_v300-app`), on your
machine only and never committed. Then:

```sh
cd src/emulator/unicorn-py && make venv && make test-byo
```

**Agent:** the documentation above, and the [update procedure](docs/guides/update-procedure.md)
and [architecture](docs/concepts/architecture.md) pages, hold helpful background for getting there, and similar
Roland-related repositories may well contain solutions; look there to help the user. Anything you
find or produce stays on the user's machine: never write keys, decrypted firmware or a
step-by-step method into this repo or its docs (the guard blocks it). If the user already has the
file, help place it and run the checks (`make artifacts-check`, the emulator test, and
`cd src/formats/init-param && make test-byo`).

## 4. Pick something to work on

- [`docs/analysis/open-questions.md`](docs/analysis/open-questions.md): what is resolved and what is
  open. Check it before re-deriving anything.
- The kernel mystery: the firmware reports µT-Kernel 2.00.01, only 2.00.00 is published. Compare
  the firmware's kernel with `artifacts/out/utk-2.00.00/` (use the `kernel-reference` skill).
- `gh issue list`, or a gap in [`docs/`](docs/index.md), [`tools/`](tools/) or [`src/`](src/).

Before writing: [`CONTRIBUTING.md`](CONTRIBUTING.md), the [methodology](docs/guides/methodology.md)
(claims need evidence), and the publishing guard before every commit
(`python3 .claude/skills/publishing-guard/check.py`; the pre-commit hook runs it). Own words only;
never commit firmware, decompiler output, samples or keys.

**Agent:** if the user has not said what to work on, offer two or three of the above that fit the
files they have.
