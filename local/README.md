# `local/` — machine-only working tree

Most of `local/` is git-ignored and never committed (`.gitignore`: `local/*`). **This README is the
one tracked exception**, so contributors can see what the machine-only side holds. `local/` is the
private, per-machine part of the project: the live analysis-pipeline runtime, the scratch tools it
builds, the grey-area decrypt/build research the public repo stops short of, and bulky outputs.

**Clean-room line.** What is *learned* here is written up in our own words in `docs/` (no key, no
ciphertext/plaintext pair, no extraction method). What is *done* here stays here. Grey-area items
below are marked 🤐 — the file's existence, purpose and black-box inputs/outputs are disclosed; the
secret middle is not. See `../PUBLISHING-POLICY.md`, `../CLAUDE.local.md` (git-ignored); the
`publishing-guard` hook blocks the rest from a commit.

---

## The agent pipeline

A multi-agent **explorer-and-verifier** pipeline that mines the firmware into a facts store, so
findings accumulate instead of evaporating. High-level spec:

- **Roles.** *Explorer* (DeepSeek) maps a territory and returns a map + ranked leads + dead-ends +
  any scratch tools it built. *Analyst* answers one narrow question with re-runnable evidence.
  *Crosscheck* re-derives a claim blind (given the subject, never the conclusion). *Manager* (Claude)
  plans, re-ranks leads, verifies the facts about to reach `docs/`, and graduates tools.
- **Flow.** Ready leads → dispatch sandboxed workers → workers reply in a fixed schema → ingest into
  `facts.db` → manager triages, verifies, and promotes confirmed facts into clean-room `docs/`.
- **Verification ladder (cheapest first).** `lint` (free, mechanical) → a blind crosscheck → a Claude
  subagent with minimal context → model escalation → the owner. A check is spent on a fact only when
  it is about to reach `docs/`, is contradicted, or many others rely on it.
- **Tool lifecycle.** Workers build scratch tools in `agents/tools/`; reused, tested ones graduate
  into `../src/analysis/` (public). Reuse first, build only the gap.
- **Store.** `facts.db` holds findings / symbols / leads / questions / lessons, each with cited,
  re-runnable evidence. CLI: `python3 ../agents/facts/facts.py --db local/agents/facts.db …`.
- **Providers / budget.** DeepSeek via OpenCode / T3, with per-role budgets and daily caps; workers
  run under the `worker.sb` sandbox. Runs via `make agents-up` / `agents-explore` / `agents-runs`.

It has a **public half** committed at the repo root and a **local runtime half** here. (The full
design doc lives under `docs/superpowers/`, which is git-ignored and **not** published.)

**Public (`../agents/`, committed):** `facts/` (the facts-store CLI), `roles.toml` (worker roles +
budgets), `workflows/` (the queue), `schemas/` (reply/fact schemas), `eval/` (known-answer
smoke-test), `sandbox/`, `render_opencode_config.py` / `render_t3_settings.py`. See
`../agents/README.md` and the `agent-pipeline` skill.

**Local runtime (`agents/`):**

| Path | Purpose · in → out |
|---|---|
| `agents/facts.db` (+ `-wal`/`-shm`) | the **facts store** (SQLite). CLI: `python3 agents/facts/facts.py --db local/agents/facts.db …`. In: worker replies + manual facts; out: findings / symbols / leads / questions / lessons |
| `agents/config.toml` | pipeline config — providers, budgets, caps |
| `agents/opencode/opencode.json` | rendered OpenCode provider config |
| `agents/t3/settings.json`, `t3/usage-host-id` | T3 preset settings + host id |
| `agents/worker.sb` | macOS sandbox profile workers run under |
| `agents/monitor_balance.sh` · `resume_balance.sh` (+ `.log`) | spend/balance watchers for the paid stack |
| `agents/tools/` | the scratch analysis tools below (reused ones graduate into `../src/analysis/`) |

## Analysis tools

Each is a small Python tool that takes the firmware image (+ args) and prints analysis; the pipeline
builds them on demand and **promotes the reused, tested ones into `../src/analysis/` (public)** —
reuse first, build only the gap. Graduation copies the tool out, repoints the registry, and the
scratch original is removed, so a graduated tool lives in exactly one place.

### Graduated → `../src/analysis/` (public, committed)

These no longer live under `agents/tools/`; the facts-DB registry points at their `src/analysis/`
path and each ships a firmware-free `--self-test`:

| Tool | What it does |
|---|---|
| `thumb-disasm` | Thumb-2 disassembler (shared library the others reuse) |
| `disasm-xref` | Thumb-2 disassembly + find cross-references |
| `allrefs` | every reference to an address, image-wide |
| `refscan` | scan references to a value |
| `word-table` | dump a region as 32-bit words (literal pools, tables) |
| `mmio-census` | census of MMIO register accesses |
| `reset-reach` | reachability from the boot/reset path |
| `store-sink` | who writes an address (store-sink scan) |
| `tcm_clock` | TCM-module / clock-path analysis |
| `systick-writer-tick-check` | SysTick writer / tick sanity check |
| `pcmt_dump` | dump PCMT records |
| `vptr-hook-test` · `vptr-writer-test` | test a vtable-pointer hook; find who writes a vptr |
| `flash-vs-runtime` | diff a flash image against observed runtime state |

### Local scratch (`agents/tools/` — 19 folders)

Not yet graduated (no reuse yet, no firmware-free test, or deliberately kept local):

| Tool | What it does |
|---|---|
| `range-xref` · `singleton-xref` | scan references into a range / find the sole caller |
| `bin2elf` | wrap a raw firmware blob as an ELF for other tooling |
| `mmio-shapes` | infer register-block shapes/offsets |
| `irq-vector` | decode the interrupt vector table |
| `qspi-table` | external-flash / QSPI table analysis |
| `task_table` · `objtable-size` | RTOS task table; kernel object-table size counts |
| `sink-read` | read a dispatch sink |
| `crc-callwatch` | watch the CRC routine's call sites |
| `app1-hdrscan` | scan the App1 header |
| `pcmt_clone_scan` · `pcmt_prefix` | clone-scan / prefix-analyse PCMT records |
| `vtable-flash-image` · `slot1-fire-test` | build a vtable-hook image; test firing through vtable slot 1 |
| `ctorlit-repack` | ctor-literal repack helper |
| `peek06-verify` | verify a peek build |
| `monitor-e18-emu` | the live-monitor **emulation harnesses** (e18, cable, midi, diag, mbox, midi-diag) |
| `monitor-e18-itcm` | an ITCM-hook monitor variant (build script + source + emu) |

## `crypto/` — decrypt / encrypt / build research (grey area 🤐)

| Path | Purpose · in → out |
|---|---|
| `crypto/key/` | the firmware **key material**. What it is exactly: 🤐 — the one thing that never leaves this folder, never printed, never referenced by content under VCS |
| `crypto/app1_crypto.py` | `info` / `decrypt` / `encrypt` / `selftest` on the App1 payload. In: a *you-sourced* update file + the key at runtime; out: a plaintext image (and back). The *how* reuses the public container parser for the boring parts and keeps the interesting part to itself 🙂 |
| `crypto/make_app_image.sh` | one step from a sourced update file to the plaintext `app.arm.bin` the emulator/QUICKSTART expect. The middle step: you guessed it 🤐 |
| `crypto/out/monitor/` | the live USB-MIDI **SysEx monitor** toolchain (our code; method is public in `docs/analysis/internals/sysex-live-roundtrip.md`) — see below |
| `crypto/out/peek/` | earlier peek/dump builds: `flash_copy.py` (auto-flasher: waits for the update-mode volume, copies, sha-verifies, unmounts), `pull_dump.py` / `dump_query.py` (pull + query a device dump), staged `sN_*` build logs |
| `crypto/out/framework/` | `inject_feature.py` — early patch/extension injector stub (the seed of the roadmapped framework) |
| `crypto/out/ctorlit/` | ctor-literal repack experiment logs |

### `crypto/out/monitor/` — the SysEx monitor toolchain (our code)

| File(s) | Purpose · in → out |
|---|---|
| `build_monitor_variant.sh` | the build pipeline: assemble → minimal-diff place+repoint → emulate → 🤐 re-pack → image. In: a `.s` + an emu harness; out: a flashable image + gate logs |
| `build_monitor*.sh`, `monitor_build*.py` | earlier per-variant build drivers |
| `gen_midi_variant.py` · `gen_cable_variant.py` | generate reply-transport variants from the base source (rewrite the emit idiom) |
| `monitor_e18*.s`, `monitor_{ping,peek,poke,rcall,rdt1,call,tcm}.s` | the monitor source variants — hook sites and reply transports we tried (e18 is the live one; midi is the host reply path) |
| `monitor_emu_*.py` | emulation harnesses that run each variant through the real CORE0 classifier and check the reply bytes/mask |
| `host/tr8s_monitor.py` | host client — `ping` / `peek` / `poke` / `call` over USB-MIDI (sends the Roland DT1 envelope, parses the `F0 7D …` reply). All host tools take a **machine-global `flock`** (`~/.cache/tr8s/monitor.lock`, same across worktrees) before opening the port, so only one session drives the single unit at a time; others wait and report who holds it (`HardwareLock`; env `TR8S_MONITOR_LOCK` / `TR8S_LOCK_TIMEOUT` / `TR8S_LOCK_FORCE`) |
| `host/diag_probe.py` · `peek_probe.py` | raw-reply probes (send one frame, dump every sysex seen) for debugging the wire |
| `host/capture_sysex.py` | capture live SysEx traffic (used to learn the real editor framing) |
| `images/` | the built flashable images — git-ignored (firmware), never listed as content |
| `OWNER-MONITOR*.md` | owner flash/handoff notes |

## Other directories

| Path | Holds |
|---|---|
| `decrypted/` | plaintext images produced from your own update file |
| `emulator-out/` | emulator run outputs |
| `exported/` | device exports / dumps pulled off your own unit (`dump/`, `live-YYYY-MM-DD/`, `pattern/`) |
| `research/` | research notes (`away-run-plan.md`, `monitor-protocol-design.md`) + raw `out/` scratch traces |
| `blog/` | blog drafts (`v0-ideas` / `v1-deepseek` / `v2-claude-era`) |
| `*.mk` | machine-local make fragments (e.g. `peek.mk`), auto-included by the root Makefile via `-include local/*.mk` |

## Rules

- Everything under `local/` **except this README** is git-ignored. Never `git add` the rest.
- Key material and any decrypt/encrypt step are machine-local — never referenced by content or path
  under version control, never published. The specifics live only in `../CLAUDE.local.md` (git-ignored).
- Public counterparts: clean-room write-ups in `docs/`; graduated tools in `../src/analysis/`; and a
  roadmapped debugger *patch* (our code only, no key) — see `../ROADMAP.md`.
