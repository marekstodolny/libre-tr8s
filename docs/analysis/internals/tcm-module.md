---
title: TCM module
summary: "What lives in the relocated fast-memory module, why it has no genuinely free space, and why a hook placed there can freeze the unit at boot."
status: draft
sources:
  - our static analysis of the v3.00 image and its scatter-load table
  - emulator runs of the kernel's object-initialisation functions
  - one hardware report of a freeze at power-on after a diagnostic hook was placed in this module
parent: Internals
grand_parent: Analysis
nav_order: 15
---

# TCM module

At start-up the C runtime copies three consecutive ranges of the image into fast tightly coupled
memory at `0x01000000`, about 70 KB in all (see [Memory map](../../concepts/memory-map.md)). This
page records what that module contains and why it is a poor place for anything new. It is
the practical lesson from an experiment that failed.

## How it gets there: the boot copy (confirmed)

The module is built at power-on by the scatter-load table (see
[How the image boots](../../concepts/boot.md)), whose `{source, destination, size, handler}`
records sit at image offset `0x600DA088`. Re-derived from the v3.00 image and independently
re-checked:

- The module is a **separate copy, not an address alias**. The first record copies `0x400` bytes
  from image offset `0x6025962C` to `0x01000000`; further records copy the code (to `0x01000400`,
  about `0x10D94` bytes) and a short tail, set up the stack region at `0x01050000`, initialise SRAM
  at `0x20000000`, and touch a device window at `0xE0043000`. So an address `R` in the module
  corresponds to image offset `0x6025962C + (R − 0x01000000)`; `0x01000000` is **not** the same
  memory as `0x60000000` — decoding the region under that alias yields garbage, which is how an
  earlier "alias" guess was ruled out.
- The copied block begins with the ARMv7-M vector table: word 0 is the initial stack pointer
  `0x01050800` (the top of the `0x01050000` stack region), and of the following 244 handler slots
  233 are module addresses in `0x0100xxxx`; the rest are the reset slot, reserved zeros, and five
  fallback handlers that stay in the main image.

### The module's own start-up (confirmed)

Once copied, the module runs an ordinary Cortex-M / µT-Kernel bring-up from its reset entry at
`0x010047A4`: it initialises the system-control block (interrupt priority, the FPU) and branches to
`main` at `0x0100492A`, which calls the kernel initialisers at `0x01005640` and `0x0100586C` and
reaches the dispatcher entry at `0x010054C8`. The initial stack pointer is taken from the reset
vector, not written explicitly. (The dispatcher *address* is confirmed; the name `knl_force_dispatch`
is our label, not independently verified.)

## What is in it (observed)

- The live ARMv7-M vector table at the start: initial stack pointer, reset vector, and the SVCall,
  PendSV and SysTick handlers. Several entries between are architecturally reserved and must stay
  zero.
- The kernel port routines and the T-Kernel runtime, including name and initialisation tables for
  the kernel object types.
- The SysEx receive engine described in [SysEx](sysex.md).
- A tail segment of 200 zero bytes, copied at boot, that looks like spare room.

## The tail segment is not spare (observed)

It is kernel object memory. The kernel's event-flag initialiser writes its list head at the start
of that segment, and 15 object-initialisation routines write into a larger range around it. In the
emulator these routines make about 1,200 writes into the region. A small pattern placed at the
start of the segment was overwritten during initialisation.

The segment also fails the other checks that a free-space search needs: 134 word references in the
image and 120 inside the module point into it.

## No free space anywhere else in the module (observed)

A scan of the 39 zero runs of at least four bytes gave one run large enough for a 24-byte
handler, and it is the kernel segment above. The largest genuine padding elsewhere is 12 bytes. The
other candidates are vector-table slots, kernel parameter-block fields, and alignment padding
between routines, each referenced or too small. Beyond the module, the zeroed object pools and the
main stack are not copied from the image, so an update cannot deliver bytes there without
rewiring the scatter table, which is unsafe.

## Why a hook here freezes the unit (inferred from a hardware report)

A diagnostic hook in the SysEx engine used the kernel segment for a small trampoline. The unit
froze **immediately after power-on, before any SysEx was sent**. That shows two things:

1. the hook site runs during boot, so it is not only on the SysEx path;
2. the trampoline bytes were overwritten by kernel initialisation, so the hook jumped into queue
   data. This matches the emulator evidence above but was not traced on hardware.

A second, much smaller hook used the same slot and had the same exposure, so the lesson is about
the slot, not the hook's contents.

## What it means

- Do not treat apparent zero padding in this module as free. Check references, branch targets and
  the kernel's initialisers first.
- Any change to this module must be safe **at boot**, not merely on the path you meant to test.
- Code placed outside the module must be reached by a branch from inside it, and that branch
  needs a slot the kernel does not overwrite. No safe arrangement is known.

See [Safety and recovery](../../guides/safety-and-recovery.md) for recovering a unit that will
not start.
