---
title: Running the emulator
summary: What the function-level emulator is and is not, what each milestone proves, how to set it up with your own application image, and how address profiles let it target other builds.
status: draft
sources:
  - src/emulator/unicorn-py/README.md
  - src/emulator/unicorn-py/selftest.py
parent: Guides
nav_order: 4
---

# Running the emulator

The repository includes a Python harness that runs parts of the TR-8S application inside
[Unicorn](https://www.unicorn-engine.org/), a CPU emulator. It is how several claims in the
[Analysis](../analysis/index.md) section were checked rather than merely read off the firmware: the
harness drives the firmware's own code on known inputs and compares the result with files a real
unit produced.

## What it is, and what it is not

[observed] It is **function-level**. It never starts from reset. It builds the memory map that
the C runtime would have built (the loaded image, the TCM module, zeroed BSS, a stack), then
calls one chosen firmware function at a time and inspects what happens. See the
[memory map](../concepts/memory-map.md) for the regions involved.

It is **not** a full-system emulator. There is no LCD, no controls, no audio path, no scheduler,
and boot initialisation does not run. Anything that depends on state built during boot is absent
unless the harness supplies it by hand. That limit is exactly where the one open blocker sits (see
[below](#where-it-stops)).

## What the milestones show

Each milestone is one module that drives a path through the firmware and asserts the result.

| Milestone | What it checks |
|---|---|
| m1 | The firmware's memory-copy routine, reached through the TCM mapping, copies correctly for 625 length and alignment cases |
| m2 | The section builder runs on a synthetic pattern (diagnostic) |
| m3 | The firmware's own stream and container-writer code produces a byte-exact export file |
| m4 | Every checksum in the file the firmware writes matches the checksums in a real device export |
| m5 | The firmware's own reader accepts the file the emulator produced |
| m6 | Real device pattern records round-trip through the firmware's writer byte for byte |
| m7 | The firmware's loaders accept the emulator's own file, copy pattern records correctly, reject an out-of-range index, and load the KIT section |
| m8 | The firmware's own top-level writer driver runs until it needs the pattern store, and stops exactly there |

The results are cross-referenced in [export path](../analysis/internals/export-path.md) and
[import path](../analysis/internals/import-path.md), and the .t8p layout is in
[.t8p container](../analysis/formats/t8p-container.md).

## Set it up

You need **your own application image**. It is not shipped, and this project does not describe how
to produce it; see [firmware image and encryption](../concepts/firmware-image-and-encryption.md)
and [bring your own files](bring-your-own-files.md). The harness expects it as the registered
product `tr8s_sys_v300-app`, at this path:

```text
artifacts/out/tr8s_sys_v300/app.arm.bin
```

Some milestones also compare against exports from **your own** unit. Put them under `local/` (also
git-ignored), under `local/exported/` (the emulator README lists the expected names).

```sh
cd src/emulator/unicorn-py
make venv          # creates .venv with unicorn 2.1.4 (pinned, see caveat below)
make test-public   # checks that need no firmware; this is what CI runs
make test-byo      # the regression net against your image; skips if there is none
```

To run one milestone with options:

```sh
.venv/bin/python emu.py m6 --records 0,1,48,96
.venv/bin/python emu.py all
```

Captures are written to `local/emulator-out/` by default. Paths can be overridden with
`TR8S_IMAGE`, `TR8S_LOCAL`, `TR8S_EMU_OUT` and `TR8S_ARTIFACTS_DIR`.

## Address profiles: other versions and your own builds

Function entry points, tables and buffers differ between firmware versions and from one custom
build to the next, so the harness keeps every such address in a data file instead of in code:
`profiles/v300.toml`, one table per module. Each entry has a role name and a short comment.

To target a different image, copy the profile, correct the addresses for that image, and point the
harness at it:

```sh
TR8S_PROFILE=/path/to/your-build.toml .venv/bin/python emu.py m3
```

[inferred] This is how a custom build can be exercised before it touches hardware, which is the
"emulate before you flash" habit in the [safety guide](safety-and-recovery.md#3-emulate-before-you-flash).
Only the v3.00 profile has been exercised so far; a real attempt on a second image will probably
expose gaps. A missing key stops the run with a clear error rather than guessing.

## Where it stops

[observed] Running the firmware's own writer driver end to end is **blocked**: the driver asks a
runtime pattern-store subsystem that only exists after boot initialisation, which a function-level
harness does not run. Milestone m8 reaches that boundary and asserts it, so the blocker is a tested
fact. See [export path](../analysis/internals/export-path.md#running-the-writer-end-to-end--partially-blocked)
and [open questions](../analysis/open-questions.md) (T20).

## What a passing result does and does not prove

A passing milestone is evidence about the container layer, not a guarantee that a real unit would
accept the file.

- **[observed] Container layer: satisfied.** The firmware's own reader accepts the emulator's file
  and rejects each tampered variant (a bad entry self-CRC, a bad header CRC, a zero-size section).
- **Section contents are not validated by that reader.** It skips over section data and never
  checks the per-section data CRC, so payload corruption is invisible at this layer. Parsing of the
  contents happens in per-family loaders that only m7 exercises, and only on the emulator's own
  data.
- **The 12-byte id constant is not interpreted here.** Setting those bytes to a different value and
  re-sealing the header CRC still passes. A zero constant is not a rejection reason; it just
  differs from a real export.
- **The CRC arithmetic is modelled.** The firmware's helpers run and write every CRC byte, but the
  hardware CRC block behind them is not part of the image, so the harness models it with a
  standard CRC-32 and calibrates that model against a real export. The model matches all four
  checked fields, so this is checked, not assumed.
- **The real top-level writer does not run end to end** (see above), so the sizes it computes are
  not reproduced; the harness drives the same call sequence instead.
- **[inferred] The entry's `+0x10` field is an item count**, not a type tag, which retires an earlier
  note that called it an export mode tag. See [.t8p container](../analysis/formats/t8p-container.md).

## Caveats

- **Unicorn version.** [observed] Version 2.1.4 loses conditional-execution (IT block) state when
  a memory hook splits a translation block. Milestone m1 passes 625 of 625 cases without the
  optional write trap and only 250 of 625 with it. The version is pinned, and the trap is off by
  default.
- **No hardware involved.** The image is only read; nothing is ever sent to a unit.
- **Your results may differ** if your image is a different build than the one the profile was
  written for. The profile, not the code, is what has to change.
