---
title: Step clock — the sequencer timebase
summary: The transport layer and tick distribution are mapped (tempo-to-period math, step-index advance, transport broadcast), but the per-step flam / probability / substep emission lives in a runtime-built player vtable method and is blocked without a decompiler.
status: draft
sources:
  - tr8s-team-update/docs/step-clock.md
  - tr8s-team-update/tasks/blocked/T10-step-clock.md
  - tr8s-team-update/tasks/done/T16-rtos-tasks.md
  - tr8s/analysis/section_accessors.md
  - tr8s/analysis/tempo_dispatch.md
parent: Internals
grand_parent: Analysis
nav_order: 5
---

# The step clock: how the sequencer advances a step

This note covers the sequencer timebase — what sets the tempo period, what advances the step
index, and how a tempo change propagates — and states plainly where the trail goes cold.
Addresses (v3.00 ARM image, base `0x60000000`) are evidence only. The real-time core of the
sequencer runs partly in the second (`0x0100xxxx`, µT-Kernel/TCM) module; the main image holds
the control/UI bridge.

## Tempo-to-period math (observed)

Tempo is stored in **tenths of a BPM** and clamped to 40.0–300.0. A tempo converter (near
`0x60006264`) turns BPM into a hardware-counter period for one 24-PPQN MIDI clock:

- divide the stored value by 10 to get BPM;
- form microseconds per quarter note (minute in µs ÷ BPM);
- divide by 24 to get microseconds per MIDI clock;
- read a block-clock frequency from a hardware timer register (near `0x40026030`), scale by a
  fixed divisor (2,000,000), and multiply to get **counter ticks per MIDI clock**, rounded and
  cached in a small state record. [observed, step-clock / section_accessors]

So tempo modifies exactly one quantity: the hardware period, in counter ticks, of one 24-PPQN
clock. Everything downstream is counting (6 clocks per step, 16 steps). A writing of the tempo
parameter triggers this recompute and sets a "tempo changed" flag. [observed] The converter is
reached only from parameter-set handlers (tempo parameter ids), i.e. it is the *tempo-parameter*
path, not the step loop itself. [observed, section_accessors]

**Shuffle** is a second, independent modifier of the same period: a shuffle parameter is turned
into a signed delta added to a base offset, which displaces where a step's event fires within the
step. [observed, step-clock]

## What advances the step index (observed)

In the main image, the step counter is a field in a clock object: step index at `+0x30`, step
count at `+0x08`, clocks-per-step at `+0x0C`, a sub-clock accumulator at `+0x28`. The advance
routine (near `0x600577FE`, entered from `0x60057930`) increments the sub-clock each timing-clock
event, and when it reaches the clocks-per-step value (6) it performs one sequencer step:
increment the step index and wrap it to zero at the step count. [observed, step-clock] This is a
counter clocked by timing-clock events — **not** an audio callback and **not** a task sleep loop.

## Transport broadcast and tick distribution (observed)

The anchor strings `StepSeqStartEvent` / `StepSeqStopEvent` are the Start/Stop transport
handlers' debug format strings (reached by PC-relative `adr`, which is why a naive reference
scan missed them). [observed, T10] They do **not** mark the step advance; they mark the
transport broadcast:

- The Start handler builds the MIDI **Start** real-time byte (`0xFA`), the Stop handler builds
  **Stop** (`0xFC`); each timestamps the event from a free-running hardware timer (near
  `0x4010B000`) and loops over **13 "player" / clock-consumer instances** held in a RAM array
  (near `0x200006C4`), delivering the event to each. [observed, T10]
- A per-pulse tick dispatcher (near `0x01010484`) loops the same 13 instances and calls each
  one's `vtable+0x24` method — the player's "clock pulse / advance" entry. [observed, T10]

So the chain, as far as the static evidence reaches, is: a tempo-derived clock pulse → the
per-pulse dispatcher → `player->vtable[+0x24](pulse)` on each of 13 instances → each player
advances its own position and emits a voice trigger and/or MIDI event. Start/Stop transitions
additionally broadcast `0xFA`/`0xFC` (and, unless suppressed, `0xF8` clocks). [observed, T10]

## Where it runs (observed)

Two RTOS tasks form the control plane: **StepSeq** (the sequencer/step-clock engine) and
**SeqDisp** (sequencer LED/display refresh). The StepSeq task body waits on an event flag and
dispatches per-bit to post Start/Stop/sync commands into the TCM transport layer. [observed,
T10/T16] There is no dedicated audio-render task (see the RTOS note).

## What is blocked, and why

Two deliverables could **not** be resolved statically, and the step-clock internals task is
recorded as **blocked**: [blocked, T10]

1. **The exact per-step flam / probability / substep emission.** The step-word bit layout is
   known from the format work (velocity low, then substep, flam, probability, sub-probability in
   higher bits), but the code that decodes it and decides what to emit lives inside the player's
   `vtable[+0x24]` method. That vtable is **constructed at runtime** on heap/SDRAM objects, so
   linear disassembly cannot follow the indirect dispatch to the method body. [blocked, T10]
   Static work in the main image did locate a read-time state machine consistent with the brief
   (a sub-trigger count drives "last of N" substep logic; probability gates emission by comparing
   a per-track parameter against a position/threshold — **no RNG constant** was found, so the
   compared value is drawn elsewhere; flam is a distinct phase and a Flam Spacing parameter
   exists, but the retrigger arithmetic was not isolated). [observed/inferred, step-clock] These
   are consistent with, but not proven by, the scheduler code.

2. **The precise reload/accumulator arithmetic that turns the cached period into the pulse
   cadence**, and the exact hardware link from the timer IRQ to the transport object. No IRQ
   vector statically references the timer block, and the player callbacks are registered at
   runtime (the relevant slots are zero in the image), so the final tick-to-sequencer edge is a
   run-time RAM pointer. [observed, step-clock]

**Why blocked:** both sit behind runtime-constructed C++ vtables and FP data-flow that a
capstone-only linear scan cannot follow, and a decompiler/data-flow tool (Ghidra via the REA
bridge) was unavailable in the analysis environment. [blocked, T10] A continuation would
decompile the TCM `vtable[+0x24]` targets (found via the player constructor that installs the
vtable) and the tempo handler that arms the pulse timer.

## Known / inferred / unknown

- **Known (observed):** tempo→period math and clamp; the step-index advance (increment/wrap);
  the Start/Stop transport handlers and the 13-instance broadcast; the per-pulse dispatcher and
  that `vtable+0x24` is the advance method; StepSeq/SeqDisp tasks.
- **Inferred:** the read-time substep/probability/flam state machine's shape; that the
  probability comparand is random/free-running (no LCG constant present).
- **Unknown / blocked:** the exact flam/probability/substep emission decode and the precise
  tempo→pulse-cadence arithmetic — both behind runtime vtables; no decompiler available.
