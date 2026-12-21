---
title: Step clock — the sequencer timebase
summary: The transport layer and tick distribution are mapped (tempo-to-period math, step-index advance, transport broadcast), and the per-step emit is now traced — through a statically built player vtable — to the gate engine and the parameter-model writes a fired step produces, ending where the audible voice is handed to the DSP / second-core side.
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

## The per-step emit and the sound trigger (traced)

The player method that fires a step turned out to be reachable after all. Its vtable is **built
statically** — the table sits in the image (near `0x600CB760`), not only on a heap object — so the
indirect dispatch can be followed. (The earlier "runtime-only vtable, no decompiler" dead end no
longer holds: that table is static, and the project now analyses the image in Ghidra.) The
per-pulse path reaches the player's **emit entry** (`vtable+0x14`, near `0x60055216`) with the
player, the current tick, the step index and the step duration. The clock-pulse entry used by the
transport dispatcher (`vtable+0x24`) is a separate phase/reset input; the step-index advance is
the sub-clock counter described above (near `0x600577FE`). [observed]

The emit arms a **gate engine** (near `0x600565A8`): it sets the gate length to about **80 % of the
step duration**, stores the tick and step byte, and raises an "armed" flag; a companion routine
closes the gate when the elapsed ticks reach that length. [observed] The note-on entry
(`vtable+0x1c`) only inserts up to **twelve records** — note, velocity, timestamps — into a small
fixed slot table on the player; it writes nothing to the DSP. [observed]

When the gate flushes, the step's result is written **into the sequencer's parameter model**, not
to any audio hardware: one packed step word under parameter id `0x420 + track*16 + step`, plus
three step-field blocks (ids near `0x4e0`, `0x590`, `0x5a0`). [observed] The step word carries
trigger flags and velocity only — it does **not** name the sample. The voice's sample identity is
the track's **kit Tone id** (parameter near `0x7a7`), resolved to a PCM-table record downstream.
[observed/inferred]

So, on the main ARM core, **a fired step produces a parameter-model write and nothing more** — no
store to the DSP aperture (`0x41100000` / `0x411A0000`) sits on this path. The audible voice is
programmed by whatever **consumes** those parameter ids: the second core / DSP side, reached either
straight from the parameter store or via the note-on forwarder into the TCM MIDI-record path. That
is the same boundary the output side shows independently — the DSP program refreshes itself from the
parameter model and the main core never writes an audio buffer (see the DSP output note). [inferred]
Following that consumer to the exact DSP voice-program write is the one remaining edge.

The read-time **flam / probability / substep** detail still lives inside this emit path and is only
partly pinned: a sub-trigger count drives "last of N" substep logic, and probability gates emission
by comparing a per-track parameter against a position/threshold — **no RNG constant** appears, so
the comparand is drawn elsewhere; flam is a distinct phase with a Flam Spacing parameter, but the
retrigger arithmetic is not yet isolated. [observed/inferred]

## Known / inferred / unknown

- **Known (observed):** tempo→period math and clamp; the step-index advance (increment/wrap);
  the Start/Stop transport handlers and the 13-instance broadcast; the per-pulse dispatcher
  (`vtable+0x24` as the clock-pulse input); the static player vtable and its emit entry
  (`vtable+0x14`); the gate engine (≈80 % gate) and the note slot table; that a fired step writes
  the parameter model (step word `0x420+track*16+step` and the `0x4e0`/`0x590`/`0x5a0` blocks) and
  makes **no** DSP-aperture write; StepSeq/SeqDisp tasks.
- **Inferred:** that the audible voice is programmed downstream by the second-core / DSP consumer
  of those parameter ids (consistent with the DSP output note); that the sample identity is the
  kit Tone id resolved to a PCM record; the shape of the substep/probability/flam state machine and
  that the probability comparand is drawn from a free-running source (no RNG constant present).
- **Unknown:** the exact consumer write that programs the DSP voice from the parameter store; the
  precise reload/accumulator arithmetic from cached period to pulse cadence; the isolated
  flam-retrigger arithmetic.
