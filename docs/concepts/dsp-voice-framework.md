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

This is a **reusable, public toolchain for writing voices for the TR-8S's BMC DSP** — for the community
and for this project to develop in. Its core is built and proven on hardware; it stands on the measured
instruction behaviour in [DSP instruction set](../analysis/internals/dsp-instruction-set.md). For the
hands-on path — writing a voice, compiling it and rendering a WAV — see
[Authoring a voice](../guides/authoring-a-voice.md).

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

```mermaid
flowchart TB
    FE["7 · front end (authoring language)"] --> IR
    subgraph core["reusable core (layers 1–6)"]
        direction TB
        IR["2 · dataflow IR"] --> OPT["3 · optimizer"] --> SCH["4 · scheduler + allocator"]
        SCH --> ASM["5 · assembler"] --> EMU["6 · emulator"]
        PRIM["1 · primitive library<br/>(hardware-confirmed ops)"] --> IR
    end
    EMU --> OUT["microcode + samples (offline)"]
```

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
  (layers 4–5, and seed primitives) was built by adopting and **correcting** that work with this
  project's hardware-measured differences, rather than from zero.
- This project's own **clean-room ISA behaviour** write-up anchors the primitive library.
- For any eventual hardware step, an ARM-side emulator already exists in this repo; that path is
  separate from the DSP framework.

## What it is today

The core is **built and proven on hardware** — in Python, test-first, under `src/dsp/` (302 tests
green): a number codec, the primitive library, the dataflow IR, the optimizer, the scheduler +
allocator with register spilling, the assembler, a bit-exact emulator and an independent disassembler,
driven by a Python front end. A voice compiles to microcode and renders to a 96 kHz WAV offline.

Instruction and block coverage is broad and **hardware-confirmed bit-for-bit**: the single-operation
arithmetic set; the multi-operation operations the device only delivers inside a packet (conditional
select, coefficient multiply-accumulate, the Newton reciprocal step); the bit/shape ops (`negate`,
`shl`/`shr`/`shrn`, `frexp`); runtime register-indexed memory; the full delay family (fixed, integer
and fractional modulated, `comb`/`allpass`) and the native delay tap `tapreq`; plus a composable block
library (one-pole and biquad filters, DC blocker, FIR) with biquad coefficient design.

Packet packing is **pairwise** — two slots per packet, over four confirmed shapes (AA/AB, AT, TTRR,
immediate overlay). The main remaining engineering is **general packing** (three or more slots, and
fusing a MAC or a conditional with a neighbour), gated on first measuring those forms' parallel-commit
behaviour on silicon.

It is licensed **GPL-3.0-or-later** (a voice you author is your own — compiler output is not covered)
and built test-first (a known graph → expected microcode and expected samples, before the code). The
sibling project's work is reimplemented here and credited, except its small, standalone number-format
codec, adopted under its MIT licence; the oscillator method is chosen from evidence of how the device
itself makes a tone, not guessed.

Beyond the toolkit, the stock DSP programs are now **live-readable from a running unit** and decode
through this instruction set (see [DSP program runtime](../analysis/internals/dsp-runtime.md)) — a
direct cross-check that the open ISA matches real firmware.

For the itemised, always-current status of every operation and block, and the full list of open edges,
see the **[roadmap](../dsp/roadmap.md)** — the single source of status; this page stays the "why it is
shaped this way" essay and does not duplicate that ledger.

## How it was proven on hardware

The assembler and the emulator are sealed together: `disasm.py` is an **independent** word-stream
decoder (derived from the ISA field layouts, not by inverting the assembler), and the `run_words` seal
(`run_words(assemble(prog)) == Emulator(prog).samples(…)`) gives the encoding behavioural ground truth.
On top of that, framework programs are run on a real unit and compared to the emulator value by value.
Two findings from that re-check shaped the tools:

- **The emulator had the multiply wrong, and hardware caught it.** A framework program run on a real
  unit disagreed with the emulator by one least-significant bit on the multiply: the chip *truncates*
  its exact product toward zero, where the emulator had rounded to nearest. Corrected, every modelled
  operation matches silicon bit for bit — the number model is confirmed against the unit, not merely
  self-consistent.
- **Feedback state lives on its own memory port.** On silicon a state cell is written and read on a
  port distinct from the one that writes a program's host-readable output; a value on the output port
  is never seen by the state read. The scheduler keeps the two apart, and that same-tick read-back is
  what register **spilling** stands on — so a voice is no longer bounded by the register count. The
  emulator alone could not have revealed this.

The hardware re-check is a standing cross-check; its harness is machine-local and never a dependency
of the public tests.

## Future front ends (deferred)

The core is proven, so the swappable front door is the natural next reach — higher-level authoring
languages, each an adapter that lowers into the same IR, picked up when a need appears.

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
  a voice, hear it simulated, get the microcode. This is the **"for people" delivery** — the item that
  turns the project's research toolchain into something the community uses, and it needs no device, no key
  and no new reverse-engineering. *The strongest next bet now that the core is proven.*

## Boundaries (what stays out, always)

The framework and everything above is public. These never enter it, published or not:

- the firmware decryption key or method,
- any Roland firmware or factory microcode bytes, or a re-encryptor,
- flashing a device.

The framework's output is microcode and simulations of your own voices. What a person does with their own
unit is their own business and is not part of this tool.
