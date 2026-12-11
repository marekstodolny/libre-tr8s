---
title: DSP voice framework — direction
summary: "A public, reusable toolchain for authoring voices for the TR-8S's BMC DSP: a dataflow IR, a packet scheduler, an assembler and an emulator, built on the measured instruction behaviour. Host-side only — it produces and simulates microcode; it does not decrypt, re-encrypt or flash anything."
parent: Concepts
nav_order: 10
status: draft
---

# DSP voice framework — direction

> Part of the **[DSP section](../dsp/index.md)** — this page is the "why it is shaped this way" essay;
> see [the toolkit](../dsp/toolkit.md) for the stage-by-stage reference and [roadmap](../dsp/roadmap.md)
> for current status.

This is the plan for a **reusable, public toolchain for writing voices for the TR-8S's BMC DSP** —
for the community and for this project to develop in. It stands on the measured instruction behaviour
in [DSP instruction set](../analysis/internals/dsp-instruction-set.md). For the hands-on path — writing
a voice, compiling it and rendering a WAV — see [Authoring a voice](../guides/authoring-a-voice.md).

**What it is:** host-side developer tooling that takes a signal description and produces DSP
microcode, with an emulator to hear and check it offline. **What it is not:** it is *not* a flasher
and *not* a decryptor. It emits microcode for a chip; getting that onto a physical unit is a separate,
owner-run concern outside this framework (see [safety model](safety-model.md),
[firmware container](firmware-image-and-encryption.md)). Because it carries no keys, no Roland code
and no firmware bytes, the whole framework is clean-room and public.

**Why host-side is the only honest shape.** On-device probing settled whether a voice could instead be
injected into the running engine by writing memory — and it cannot. The audio output is a hardware
serial stream with no writable buffer, the running program window self-refreshes from a source within
about a second (a poke is erased), and stock voice parameters live on the CPU side, not as lone DSP
coefficients. See [DSP audio output path](../analysis/internals/dsp-audio-output.md) and
[on-device DSP probing](../analysis/internals/on-device-dsp-probing.md). So getting a designed voice to
*sound* means the device's own loader installing a changed program — a firmware-delivery step — which is
exactly the owner-run concern this framework stops short of. The framework's job is to make a correct
program; delivery stays separate and out of scope.

## Why not just hand-write microcode

The hard, distinctive part of this target is **not syntax** — it is **scheduling**. The BMC DSP is a
statically-scheduled, free-running processor: heterogeneous units (arithmetic, compare/select,
multiply-accumulate, conditional, transfer) are packed into fixed instruction packets that run every
tick, with registers and memory cells to allocate and timing rules to honour. Turning a signal graph
into packed packets is the real work. So the framework is built around an **intermediate
representation and a scheduler**, and the authoring language is a swappable front door on top.

## Architecture (layers, bottom-up)

1. **Primitive library** — the instruction behaviours confirmed on hardware (multiply-accumulate with
   its product gate and coefficient path, add/subtract, min/max, saturate/wrap/triangle/phase shaping,
   a Newton-Raphson reciprocal step, conditional execution, load/store/tap). Each is a typed node with
   a known meaning.
2. **Dataflow IR** — nodes are primitives, edges are values. Chip-shaped but language-agnostic; this is
   the asset every front end lowers into.
3. **Optimizer** — a behaviour-preserving pass over the IR before lowering: constant folding (evaluated
   with the emulator's own exact number semantics, so a folded constant is bit-identical to running the
   op), common-subexpression elimination, and dead-code elimination. Folding is applied only when the
   folded value re-encodes exactly, so the assemble↔emulate seal stays bit-exact.
4. **Scheduler + allocator** — packs IR nodes into the unit slots of each packet, assigns registers and
   memory cells, honours the processor's timing and memory rules. This is the core engineering. Two
   memory facts here were measured on hardware, not assumed: feedback **state cells live on their own
   memory port**, separate from the port that writes a program's host-readable output — a value written
   to the output port is never read back by the state read, so the generated code keeps the two apart.
   That same state cell reads back a value written to it earlier in the same tick, which is exactly what
   a spill slot needs, so when a graph has more simultaneously-live values than the register file the
   allocator **spills** the least-soon-needed one to a scratch state cell and reloads it before use —
   graphs are no longer bounded by the register count.
5. **Assembler** — turns packed packets into the final microcode words.
6. **Emulator** — runs a program offline so a voice can be heard and checked without hardware.
7. **Front end (authoring language)** — how a person writes the signal graph. Deliberately swappable
   (see "Future"); a first one ships: a Python-expression front end where `+`/`*`/`-` build IR nodes
   and scalars lift to constants, with the fused multiply-accumulate forms kept as explicit calls
   (they truncate once where `*` then `+` truncates twice).

Layers 1–6 are the reusable core. A hardware **loader** (to run a finished program on a real unit) is a
small, separate stub, not part of the framework and not required to develop — the emulator validates
everything offline.

## What we reuse

- A sibling reverse-engineering project on the **same BMC silicon** (SYSTEM-1/8 and Fantom-0 lineage)
  already provides a working **assembler, emulator and hand-authored example voices**. The core
  (layers 4–5, and seed primitives) is largely a matter of adopting and **correcting** that work with
  this project's hardware-measured differences, not building from zero.
- This project's own **clean-room ISA behaviour** write-up anchors the primitive library.
- For any eventual hardware step, an ARM-side emulator already exists in this repo; that path is
  separate from the DSP framework.

## Plan

### Phase 1 — the core (building now)

Build and prove the reusable core, **in Python**, test-first:

- the **primitive library** of hardware-confirmed operations,
- the **dataflow IR** (a typed value graph),
- the **scheduler + allocator** (the real work),
- a **bit-exact emulator** that models the measured number format and unit semantics, so its output can
  be checked word-for-word against real hardware,
- a thin, owned **signal-graph front end** to drive it,
- deliverable: a **hello-world phasor** rendered to audio, then a **440 Hz sine** as the first real voice.

Decisions for Phase 1: licensed **GPL-3.0-or-later** (a voice you author is your own — compiler output is
not covered); the sibling project's work is **reimplemented** here (credited) except its small, standalone
number-format codec, which is adopted under its MIT licence; built **test-first** (a known graph → expected
microcode and expected samples, before the code). The sine's oscillator method is chosen from evidence of
how the device itself makes a tone, not guessed.

### Phase 2 — hardening

- **The asm↔emu loop is closed (done).** `disasm.py` is an independent word-stream decoder (derived
  from the ISA field layouts, not by inverting the assembler), and `run_words` decodes the
  assembler's actual output and runs it through the emulator. The seal
  `run_words(assemble(prog)) == Emulator(prog).samples(…)` holds for the phasor and a two-state
  mixer, so the assembler's bit-level encoding now has behavioural ground truth — the one module
  that stood on its own word in Phase 1 is verified end-to-end.
- **The hardware re-check holds (done), and it caught a real emulator bug.** Framework-built programs
  were run on a real unit through the local measurement harness and compared to the emulator, value by
  value. A deterministic stateless program matched bit for bit immediately; re-checking the sine
  voice's arithmetic then exposed a one-least-significant-bit disagreement in the **multiply**. The
  cause was the emulator, not the chip: the hardware multiply **truncates** its exact product toward
  zero, while the emulator had been rounding to nearest. With the emulator corrected to truncate, every
  operation in the Phase-1 set — add, wrap, the triangle fold, the multiply, constants and stores —
  now matches silicon **bit for bit**. This is exactly what a hardware re-check is for: the emulator's
  number model is now confirmed against the real unit, not merely self-consistent. The harness stays
  machine-local and is never a dependency of the public tests.
- **The arithmetic primitive set is broad and hardware-confirmed (done).** Beyond the first few
  operations, the library now covers the device's single-operation arithmetic end to end: add and
  reverse-subtract, the exact-product multiply, a **fused multiply-accumulate** family (product plus
  an accumulator, and the negated and reversed variants) and a three-input sum, together with the
  compare/select shaping operations — minimum, maximum, absolute value and a hard clamp, alongside
  the earlier wrap and triangle fold. Each was measured on a real unit and matches **bit for bit**,
  and the assembler emits exactly the words the hardware was measured with. The fused
  multiply-accumulate is not the same as a multiply followed by an add: the device keeps the full
  product and rounds once, so it is offered as its own primitive rather than being synthesised from
  two. All of this is modelled in the same exact-integer number model, so there is a single, tested
  re-encoding path shared by sums and products.
- **The multi-operation operations have landed (done).** The four operations the device delivers
  *only* inside multi-op packets are now built and hardware-confirmed: a **conditional select**
  (compare then a predicated two-move), the **coefficient multiply-accumulate** (`cmac`), and the
  **Newton-Raphson reciprocal step** (a multi-output op, which drove the small emulator change for
  ops that write more than one value). The scheduler also packs **two independent A-class operations**
  into one parallel-commit packet (look-ahead "AA" packing), so the already-working arithmetic is no
  longer strictly one-op-per-packet.
- Still open — the remaining work is **structural, not more primitives**.

#### Near-term next steps (in order)

The single-operation arithmetic set, the first multi-operation operations (select, `cmac`, the
reciprocal step) and register spilling are all complete and hardware-confirmed. What is left is
ranked by weight.

1. **General multi-unit packet packing** — the biggest remaining piece. The scheduler now packs two
   independent arithmetic ops into one packet, and also an arithmetic op together with an
   order op (minimum/maximum) when both carry plain register operands — both forms are slot-free and
   hardware-confirmed. What still needs a **post-body slot bit-stream** is a packet whose second op
   takes an *immediate* or a compare/multiply operand; packing those classes together needs a
   slot-array encoder subsystem (the layout is known from the sister project's spec). Until it exists,
   that mixed-class work is emitted one op per packet — correct, just not dense.
2. **Runtime-indexed memory has landed (done).** A **phase register selects a slot in an on-chip
   table bank** — the read/write pair that makes **wavetable lookup** and **modulated delay**
   possible. It is hardware-confirmed on a real unit: a value written at one index and read back at
   that index round-trips, and two values written at two indices each read back their own, so the
   address genuinely tracks the phase register rather than aliasing one cell. A `wavetable(table,
   phase)` front-end operation and a worked wavetable-oscillator voice are built on it, sealed
   bit-exact. On the same indexed-memory ops, the **delay family is shipped and sealed**: fixed
   `delay`, **integer-sample `delay_mod` (modulated delay)**, **fractional `delay_mod_frac` (sub-sample
   linear interpolation)**, and `comb`/`allpass` reverb primitives. The composable fractional delay
   recovers `frac(d)` from an identity ramp read through the table indexer and blends the two straddling
   taps — sealed bit-exact, independent of any native tap. The **native `tapreq` tap** stays unencoded
   (it no-ops in an isolated monitor install, so there is nothing to seal), but its behaviour is no longer
   open: it was **measured acoustically on a running unit** and **interpolates sub-sample, linearly** —
   the same 2-tap blend the composable block uses, now confirmed against hardware
   ([delay interpolation](../analysis/internals/delay-interpolation.md)).
3. **Remaining transfer / special forms** — the indexed read/write and the full delay family (fixed,
   modulated, fractional) are mapped and shipped; what is left is broadcast / paged loads and the native
   `tapreq` tap, still an open investigation (now with a prepared acoustic path to measure it).
4. **Bit/shape operations** — *shipped.* `negate`, the native shift ops (`shl`/`shr`/`shrn`) and
   exponent-extract (`frexp`) are modelled, sealed, and **hardware-confirmed bit-exact** on the 3.0e
   unit.

### Future — to consider (deferred)

Higher-level authoring front ends, each an adapter that lowers into the same IR. None is a dependency of
Phase 1; they are picked up only once the core is proven on hardware.

- **FAUST** — the dominant open-source DSP language, with a large standard library and an existing
  community. No off-the-shelf backend emits custom microcode, so this means consuming FAUST's signal
  graph and writing the lowering into our IR. Highest reach, highest build cost. *Consider when the core
  is stable and we want an established language people already know.*
- **Cmajor** — a modern, actively developed audio-DSP language (spiritual successor to SOUL); same shape
  of effort as FAUST. *Consider as an alternative front end if its toolchain fits better.*
- **Vult** — a small functional DSP language aimed at embedded/eurorack; a lighter backend target than
  FAUST. *Consider as the lightest external-language option.*
- **A bespoke language** (e.g. a Racket `#lang`) — fully owned, strong DSL ergonomics, smaller ecosystem.
  *Consider if we want a language shaped exactly to this chip.*
- **An LLVM backend** — do it once and every LLVM front end (C, Rust, Cmajor, FAUST) targets the chip for
  free; a large, multi-stage effort. *Consider only if this grows into a serious platform.*
- **A Rust / WebAssembly port + browser playground** — rebuild the proven Python core in Rust and compile
  it to WebAssembly, so the whole thing — compiler and emulator — runs in a web page with no install: write
  a voice, hear it simulated, get the microcode. This is the "for people" delivery, but it is a **separate
  milestone after the Python core is proven**, not part of Phase 1. *Consider once Phase 1 works end-to-end.*

## Boundaries (what stays out, always)

The framework and everything above is public. These never enter it, published or not:

- the firmware decryption key or method,
- any Roland firmware or factory microcode bytes, or a re-encryptor,
- flashing a device.

The framework's output is microcode and simulations of your own voices. What a person does with their own
unit is their own business and is not part of this tool.

## Status

Phase-1 core **built 2026-12-07** (Python, test-first): codec, primitives (add, wrap), dataflow IR,
scheduler + linear-scan allocator, assembler, bit-exact emulator, and a hello-world phasor rendered to
a 96 kHz WAV — end-to-end, 18 passing tests, under `src/dsp/`. Phase 2 **closed the asm↔emu loop**
2026-12-08 (independent word decoder + `run_words` seal), the hardware re-check caught and fixed the
multiply rounding, the 440 Hz sine voice landed, and the **single-operation arithmetic instruction
set is now broad and hardware-confirmed bit-for-bit** — add/reverse-subtract, the exact-product
multiply, the fused multiply-accumulate family, a three-input sum, and minimum/maximum/absolute/clamp
alongside wrap and the triangle fold (66 passing tests). What remains is structural, not more
primitives: multi-unit packet packing, and the conditional-execution and coefficient-accumulate
operations that the device only delivers as multi-operation packets. Deferred to later milestones:
the Rust/WASM port and browser playground, and higher-level language front ends (FAUST, Cmajor, Vult,
bespoke, LLVM).

**Since then:** the first **multi-operation operations** landed and were hardware-confirmed — a
conditional select, the coefficient multiply-accumulate, and the Newton-Raphson reciprocal step
(a multi-output op) — alongside **look-ahead "AA" packing** of two independent arithmetic ops into one
parallel-commit packet. A composable block library (one-pole and biquad filters, a DC blocker, FIR, a
sample delay) and biquad coefficient design followed, with a worked filtered-saw voice and an
authoring how-to; and **register spilling**, so a voice is no longer limited to the register count. A
hardware re-check of the **feedback path** proved decisive: on silicon a state cell is written and read
on a port distinct from the output port, which the emulator alone could not reveal — the generated code
now uses the correct port, and a one-pole filter was confirmed running bit-identical to the emulator on
a real unit. Independent arithmetic-plus-order (minimum/maximum) packets with register operands now
pack slot-free too, and **runtime register-indexed memory** landed and was hardware-confirmed — a phase
register selects a slot in an on-chip table bank (write-then-read round-trips, and two indices read back
their own values, so the address tracks the phase, not a single aliased cell). A `wavetable(table,
phase)` operation and a wavetable-oscillator voice are built on it, sealed bit-exact.

**Now (2026-12-10):** the structural items above are shipped. **General multi-unit packing** is done and
hardware-confirmed — the slot-array encoder (immediate overlay, AT, and two-transfer TTRR), all enabled.
The **delay family** is shipped and sealed: fixed `delay`, **integer-sample `delay_mod` (modulated
delay)**, **fractional `delay_mod_frac` (sub-sample linear interpolation, `frac(d)` from an identity
ramp)**, and `comb`/`allpass` reverb. The native `tapreq` tap stays unencoded (it no-ops in an isolated
install, nothing to seal), but its behaviour is **measured on hardware**: the stock delay **interpolates
sub-sample, linearly**, confirming the composable model (acoustic measurement,
[delay interpolation](../analysis/internals/delay-interpolation.md)). The **bit/shape ops** `negate`, shift (`shl`/`shr`/`shrn`) and exponent-extract
(`frexp`) are shipped and **hardware-confirmed bit-exact** on the 3.0e unit. **297 tests** green. Beyond the toolkit, the stock DSP
programs are now **live-readable from a running unit** and decode through this instruction set (see the
[DSP program runtime](../analysis/internals/dsp-runtime.md) note) — a direct cross-check that the open
ISA matches real firmware.
