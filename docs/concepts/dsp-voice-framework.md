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
in [DSP instruction set](../analysis/internals/dsp-instruction-set.md).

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
3. **Scheduler + allocator** — packs IR nodes into the unit slots of each packet, assigns registers and
   memory cells, honours the processor's timing and memory rules. This is the core engineering.
4. **Assembler** — turns packed packets into the final microcode words.
5. **Emulator** — runs a program offline so a voice can be heard and checked without hardware.
6. **Front end (authoring language)** — how a person writes the signal graph. Deliberately swappable
   (see "Future").

Layers 1–5 are the reusable core. A hardware **loader** (to run a finished program on a real unit) is a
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

Build and prove the reusable core:

- the **primitive library** of hardware-confirmed operations,
- the **dataflow IR**,
- the **scheduler + allocator** (the real work),
- adopt and correct the sibling **assembler** and **emulator**,
- a thin, owned **signal-graph front end** to drive it,
- deliverable: a **hello-world voice**, emulator-validated, with a clear path to iterate.

Prototype the IR and scheduler in **Python** first (fast, reuses the sibling tooling, easy to validate),
then port the proven core toward a **Rust / WebAssembly** build so the whole thing — compiler and
emulator — can run in a browser playground with no install. That browser playground is the "for people"
artifact: write a voice, hear it simulated, get the microcode, in a web page.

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
- **Browser playground polish** — if the Rust/WASM port in Phase 1 lands minimally, a fuller web authoring
  environment is a natural follow-on. *Consider once a front end exists.*

## Boundaries (what stays out, always)

The framework and everything above is public. These never enter it, published or not:

- the firmware decryption key or method,
- any Roland firmware or factory microcode bytes, or a re-encryptor,
- flashing a device.

The framework's output is microcode and simulations of your own voices. What a person does with their own
unit is their own business and is not part of this tool.

## Status

Phase-1 core greenlit 2026-12-07. Higher-level language front ends (FAUST, Cmajor, Vult, bespoke, LLVM)
recorded here as future options, not yet started.
