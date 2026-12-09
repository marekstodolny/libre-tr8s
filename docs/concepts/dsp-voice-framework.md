---
title: DSP voice framework — direction
summary: "A public, reusable toolchain for authoring voices for the TR-8S's BMC DSP: a dataflow IR, a packet scheduler, an assembler and an emulator, built on the measured instruction behaviour. Host-side only — it produces and simulates microcode; it does not decrypt, re-encrypt or flash anything."
parent: Concepts
nav_order: 10
status: draft
---

# DSP voice framework — direction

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
- Still open — the remaining work is **structural, not more primitives**.

#### Near-term next steps (in order)

The single-operation arithmetic set is complete and hardware-confirmed. What is left is ranked by
weight; the first item unblocks the two that follow it.

1. **Multi-unit packet packing** — the biggest piece, and the prerequisite for items 2 and 3. Phase 1
   places one operation per packet: correct, but not dense. The device delivers the conditional and
   coefficient operations *only* as multi-operation packets, so no amount of extra primitives reaches
   them until the scheduler can pack several unit slots into one packet. This is the core scheduling
   work the framework was built around.
2. **Conditional execution** — the device predicates whether an operation runs on the result of a
   comparison. Two sub-problems: the assembler/emulator side (a multi-unit conditional packet plus a
   flags model), and a **front-end design decision — how a branch or a select appears in a dataflow
   graph**. That design choice shapes the permanent public core and is hard to reverse, so it is made
   deliberately and recorded, then built on a branch and reviewed before it lands.
3. **Coefficient multiply-accumulate** (a product plus a separately-scaled term in one packet) —
   needs a short **hardware-measurement campaign** to pin the coefficient word encoding, then folds
   in once multi-unit packets (item 1) exist.
4. **Reciprocal step** (a Newton-Raphson refinement) — a multi-output operation (one op writes more
   than one value), so it needs a small emulator change. Folds neatly into a voice once item 1 exists.
5. **Transfer / special forms** — still unmapped. Needs further analysis of the on-device transfer
   path before the behaviour can be measured and modelled; tracked as an open investigation.
6. **Remaining bit/shape operations** (negate, shift, exponent-extract) — low value and not blocking:
   reverse-subtract already covers negation, and a couple of the shaping encodings need re-measuring
   before they are trustworthy. Deferred until the structural items above are done.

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

**Since then:** a composable block library (one-pole and biquad filters, a DC blocker, FIR, a sample
delay) and biquad coefficient design, with a worked filtered-saw voice and an authoring how-to;
look-ahead packing of independent arithmetic ops into shared packets; and **register spilling**, so a
voice is no longer limited to the register count. A hardware re-check of the **feedback path** proved
decisive: on silicon a state cell is written and read on a port distinct from the output port, which
the emulator alone could not reveal — the generated code now uses the correct port, and a one-pole
filter was confirmed running bit-identical to the emulator on a real unit.
