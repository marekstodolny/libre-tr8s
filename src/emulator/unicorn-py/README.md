# TR-8S emulation harness

Function-level Unicorn emulation of the TR-8S application image (ARMv7-M Thumb, linked at
`0x60000000`).  The harness never starts from reset: it builds the memory map the
C runtime would have built (scatter-load image + TCM + zeroed BSS), sets a stack, and calls one
chosen function at a time.  All addresses are device addresses; `file offset = address - 0x60000000`.

`emu.py` is the only entry point:

## Setup (BYO)

The harness runs **your own** application image; none is shipped here. It is registered in
`artifacts/MANIFEST` as the product `tr8s_sys_v300-app` (derived from the update file
`tr8s_sys_v300`) and expected at `artifacts/out/tr8s_sys_v300/app.arm.bin`. You produce it
privately; this repository provides no method for that.

```sh
make venv                 # .venv with unicorn==2.1.4 (pinned: see the IT-block caveat below)
make test-public          # firmware-free checks (CI runs these)
make test-byo             # the milestone regression net; skips if there is no image
```

Inputs and outputs are configurable (see `paths.py`): `TR8S_IMAGE`, `TR8S_LOCAL` (your own device
exports used as reference data, default `<repo>/local`), `TR8S_EMU_OUT` (captures, default
`<repo>/local/emulator-out`).

## Address profiles

Function entry points, tables and buffers differ between firmware versions and custom builds, so
they are data, not code: `profiles/v300.toml` holds one table per module (`fwprofile.py` loads it).
Run against another version or your own build with `TR8S_PROFILE=<path-to-your.toml>`. Names and
comments describe roles in our own words. Addresses that appear only inside docstrings and comments
are v3.00 commentary; the roughly 35 literals still inline in code are the next candidates to move
into the profile.

```
.venv/bin/python emu.py all          # m1..m8 in order
.venv/bin/python emu.py m6 --records 0,1,48,96
.venv/bin/python selftest.py         # regression net: verdicts + frozen capture hashes
```

## Layout

```
src/emulator/unicorn-py/
  paths.py              where inputs are read and outputs written (env-overridable)
  fwprofile.py          loads the per-version address profile
  profiles/v300.toml    the address constants, one table per module
  emu.py                CLI only: argument parsing, milestone dispatch; no emulation logic
  harness/
    __init__.py         Harness: the object every layer receives (image, CPU, stubs, state)
    memory.py           memory map: image, TCM segments, BSS zeroing, SRAM, scratch, stack
    cpu.py              Unicorn wrapper: maps, register seeding, call-until-return, faults
    stubs.py            file API (open/fread/fwrite/fseek/close), malloc/free, kernel services
    devices.py          CRC peripheral 0x40105000, block-device sink, stream device, vtable stubs
    trace.py            instruction-hook helpers (write trap) and hexdump
  targets/
    stream_table.py     firmware stream-table init 0x6000812A and the objects it builds
    section_write.py    section builder 0x6000FA76 and the staging input it reads
    container.py        container writer sequence: open, header, entry, payload, CRCs, close
    container_read.py   reader 0x6000C7C2, wrappers 0x6008974C/0x600899BC/0x60089B12,
                        record copy 0x60010EC0 -> 0x6000C904, Thumb-BL decoder
  milestones/
    __init__.py         OUT_DIR (capture directory), the package's only path anchor
    m1_copy.py .. m7_loaders.py     one module per milestone, each run(h, verbose=True) -> bool
    m8_driver.py        runs the firmware's own writer driver and asserts where it stops: the T20
                        blocker, see below
  t8pcheck.py           the single .t8p format parser (host-side, imported by milestones)
  selftest.py           subprocess regression net; freezes capture hashes
```

Dependency direction is one-way: **milestones -> targets -> harness**.  `harness/` never imports
`targets/`; no module imports `milestones/`.  Target modules may import each other (e.g.
`container_read` uses `container.prepare_container`).  `t8pcheck` is a standalone host parser.

## How to add a milestone

1. Create `milestones/mN_name.py` with `def run(h, verbose=True): ... return ok` (bool).  Use
   `from . import OUT_DIR` for capture paths; never `__file__`, which would point into
   `milestones/`.  `verbose` is part of the interface but is intentionally not consulted yet:
   stdout is what `selftest.py` checks.
2. Add high-level address constants to the profile (`profiles/*.toml`, in the table of the target
   module that owns the firmware path), not to the milestone; only milestone-specific inputs (export paths, record indices, scratch buffers) stay
   in the milestone.
3. Wire it in `emu.py`: import the module, add it to `choices`, and add a dispatch branch.  Keep
   `m2` out of the aggregate `ok` if it is diagnostic-only, as it is today.
4. Add assertions to `selftest.py` (verdict strings, counters, frozen-file hashes).  Frozen files
   are byte-exact; regenerate and compare, never update a hash without evidence the bytes changed.
5. Run `.venv/bin/python selftest.py` and `emu.py all`; compare the full stdout with the previous
   run -- that catches changed call order or extra firmware calls.

## How to add a target

1. Create `targets/<path>.py` with a module docstring naming the firmware function(s) it drives.
   Address constants carry a trailing comment with the signature or the call site.
2. Write functions as `fn(h, ...)`; put every address it needs in that module or import it from
   the owner.  Function bodies are moved firmware-driving sequences; a target must not print or
   decide pass/fail -- it returns `CallResult`/data and milestones report.
3. If the path needs a new syscall/leaf, add it to `harness/stubs.py` (kernel/file/malloc) or
   `harness/devices.py` (peripheral/synthesised object) and install it from that module's
   `install()`.  Add the address+comment there, not in the target.
4. Only reach for `harness/cpu.py` for execution-model changes (register seeding, fault handling),
   and `harness/memory.py` for map changes.  New mapped pages go through `map_image`.
5. Prove it: a milestone that calls it, plus a selftest assertion.  If it writes a canonical
   capture, freeze its sha256.

## The T20 blocker (what m8 proves)

A fully firmware-driven export is blocked: the firmware's own per-section driver queries a
pattern-store subsystem that only exists after boot initialisation, which a function-level harness
does not run. `m8` reaches that boundary and asserts it, so the blocker is a tested fact, not a
note. Background and status: [export path](../../../docs/analysis/internals/export-path.md#running-the-writer-end-to-end--partially-blocked)
and [open questions](../../../docs/analysis/open-questions.md) (T20).

## Unicorn IT-block caveat

Unicorn 2.1.4 loses IT-block state when a hook splits a translation block, so `IT`-predicated
sequences execute wrongly if a memory hook fires mid-block.  Measured with m1: `emu.py m1` is
625/625, while `emu.py m1 --trap` is 250/625 (the failures are exactly the lengths whose tail uses
the `it`-predicated byte loop).  Consequences:

* the write trap (`--trap`) is opt-in and diagnostic only -- never use its output as a
  correctness oracle; verify by reading the destination back;
* do not add `UC_HOOK_MEM_READ/WRITE` over code the firmware executes, and do not read state with
  a hook when a `call()` return value will do.

## Instruction hooks only

Stubs are `UC_HOOK_CODE` hooks on a function-entry address (`hook_add(..., begin=even,
end=even|1)`), and the callback returns by writing `LR` into `PC` keeping the Thumb bit -- writing
an even PC switches Unicorn to ARM state.  Keep it that way: no stepping hooks, no
instruction-level rewriting, and the only memory hooks in the tree are the write trap (opt-in) and
the CRC peripheral register model at `0x40105000`, which is a data-store hook required to emulate
the peripheral.  A stub must not touch the host filesystem; `FileStubs` keeps all bytes in memory.

## Inputs and outputs

Read-only: the application image (`TR8S_IMAGE`, default `artifacts/out/tr8s_sys_v300/app.arm.bin`),
`--tcm` (optional) and the m6 fixture exports under `<TR8S_LOCAL>/exported/`.  Written:
`m3_capture.t8p`, `m4_capture.t8p`, `m6_capture*.t8p` in `TR8S_EMU_OUT` (default
`<repo>/local/emulator-out`, gitignored; non-default m6 runs use a suffixed name).  The image is
opened read-only; hardware is never involved.
