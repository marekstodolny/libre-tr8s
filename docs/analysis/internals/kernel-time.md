---
title: Kernel time — the boot-relative clock and the dead set-time path
summary: "The app's time source is the kernel's monotonic tick plus a real-time offset that is always zero: the offset is cleared twice at boot and the only routine that could write it is compiled in but unreachable, so v3.00 has no settable wall-clock and every timestamp is elapsed-since-boot."
status: draft
sources:
  - our static analysis of the v3.00 image (veneer map, store-sink scan, boot init chain)
  - an independent blind re-derivation with a second disassembler toolchain
  - a one-to-one match of the two time bodies against the held µT-Kernel 2.00.00 source
parent: Internals
grand_parent: Analysis
nav_order: 16
---

# Kernel time — the boot-relative clock and the dead set-time path

The sequencer's musical timebase is a different thing, covered in
[Step clock](step-clock.md). This page is about the *kernel* clock: the running count of
milliseconds the firmware keeps, what the application is handed when it asks for the time, and why
that value is elapsed time since power-on rather than a wall-clock date.

## What the app is handed (observed)

The kernel keeps two adjacent 64-bit words in the [TCM module](tcm-module.md): a **monotonic tick
counter** at `0x01011200`, incremented by one per SysTick (1 ms per unit), and a **real-time
offset** at `0x01011208`. "Real time" is formed by adding the two.

The application never reaches these words directly — the running app lives in SDRAM and the clock
lives in the TCM kernel, and this build has no supervisor-call dispatch. Instead there is a single
veneer (`0x600798AC`) that jumps to one kernel entry (`0x01003CEE`). That entry locks, reads both
64-bit words, adds them with carry, and returns the sum through a caller-supplied pointer. Every
one of the five application call sites then keeps only the low 32 bits, so what the app actually
consumes is a **wrapping 32-bit millisecond stamp**.

A sibling kernel routine (`0x01003D38`) reads only the counter, not the offset. Matched against the
µT-Kernel source, the pair are the standard `get_tim` (counter + offset) and `get_otm` (counter
only, "operating time"). Only `get_tim` has a veneer; the operating-time variant has no veneer, no
caller and no pointer anywhere in the image, so the app is never given it.

## The offset is always zero (observed, independently confirmed)

Because the offset word is never anything but zero, "real time" collapses to the monotonic tick:
the clock counts up from power-on and nothing shifts it to a calendar date. Two independent facts
establish this, and a blind re-derivation with a second toolchain reproduced both from scratch.

- **It starts at zero.** The offset is cleared on two separate boot paths. The early copy that
  builds the TCM module (see [TCM module](tcm-module.md)) copies the word from a source block that
  is entirely zero, and then the kernel's timer-init routine (`0x01004D68`, the timer entry in the
  module-init table) explicitly stores zero to both the counter and the offset. So the app starts
  with both at zero regardless of what any earlier boot stage left in that memory.
- **Nothing reachable changes it.** Exactly one routine stores a non-zero value to the offset: a
  **set-time** body at `0x01003CA0` (the µT-Kernel `set_tim`, which writes *requested-time minus
  current-counter* into the offset). That routine is **compiled in but unreachable** — no branch
  targets it, no veneer builds its address, and no pointer word in the image equals its address.
  It is dead code. A control check in the same scan does find ordinary callers of other kernel
  routines, so the absence is real, not a tooling artefact.

### How "no writer" was established (inferred — a method note)

An early pass concluded "nothing writes the offset" from a reference count: the constant
`0x01011208` appears as a literal exactly once in the image. That reasoning was **wrong in method
even though its conclusion held**. A single literal pool word can be loaded by more than one
function — here it is loaded by both the get-time body (which reads it) and the set-time body
(which writes it). Counting pool words answers "how many pools name this address", not "how many
code sites use it". The reliable test for "who writes X" is a **store-sink scan** — track which
code builds the address and then look for a store — not a literal count. The corrected scan is what
found the set-time writer and then showed it was unreachable.

## What it means (inferred)

- v3.00 has **no settable wall-clock**. There is no exposed path to set the date/time, because the
  one routine that would do it is dead.
- Every timestamp the firmware produces (for example a record's created-at field) is therefore
  **elapsed time since the unit last booted**, not an absolute date. Two stamps can be compared for
  ordering and spacing within a session, but carry no calendar meaning and reset at power-off.

## Open / unknown

- The unreachability is a **static** result. A run-time computed indirect dispatch into the
  set-time body — for example a function pointer written into RAM during operation — would not show
  up in a static scan. None is observed, but it is not ruled out.
- A different firmware version could expose a veneer or syscall-table entry to the set-time body,
  which would make the offset settable and turn every stamp into absolute time. Whether any other
  version does is still open — see [Open questions](../open-questions.md).

See also [RTOS tasks](rtos-tasks.md) for the kernel task list and [TCM module](tcm-module.md) for
the boot copy and the module-init table this clock is wired up by.
