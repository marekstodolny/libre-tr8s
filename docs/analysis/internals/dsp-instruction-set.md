---
title: DSP instruction set — measured behaviour
summary: "What the TR-8S voice DSP's instruction classes actually compute, recovered by running known microcode on real hardware and reading the results. Behaviour here; the opcode encodings are facts and live in the toolkit code (src/dsp)."
status: draft
sources:
  - hardware measurement on a running TR-8S (load a known program into a DSP program window, run one processing tick, read the result registers back, restore)
  - cross-checked against an independent open model of the same BMC-DSP silicon from a sister reverse-engineering project (SYSTEM-1/8 and Fantom-0 lineage)
parent: Internals
grand_parent: Analysis
nav_order: 21
---

# DSP instruction set — measured behaviour

> The evidence note for the **[DSP section](../../dsp/index.md)**. For the toolkit's view of these
> operations and how they are modelled, see [Instruction set](../../dsp/instruction-set.md).

This page records **what the voice DSP's instructions do**. The opcode/field encodings are facts about
the silicon and are published too — they live in the toolkit's assembler and disassembler
([`src/dsp/`](../../dsp/toolkit.md)), where they are executable, rather than re-tabulated as prose
here. What stays machine-local is the measurement scaffolding (the exact probe programs and the harness
that pokes a live unit): device-specific research tooling, not behaviour. And the hard clean-room lines
hold throughout — Roland's own synthesis microcode, the decryption key and method, and any firmware
bytes are never published (see the [publishing policy](../../../PUBLISHING-POLICY.md) and
[scope-and-ceiling](../../concepts/scope-and-ceiling.md)).

Everything below was observed on a running unit, not inferred from the image. Where a result matches
or diverges from the independent open model of this silicon, that is noted.

## How it was measured (clean-room method)

The firmware's own loader copies a program verbatim into a DSP's program-RAM window and the DSP runs
it on the next processing tick (see the "load route" and "operational program" items in
[open-questions](../open-questions.md)). The measurement reuses exactly that path:

1. Install a small, known program into a DSP program window.
2. Deliver operands as **constants baked into the program** (the volatile input bank is unreliable for
   seeding, so operands travel inside the instructions themselves).
3. Let it run one tick.
4. Read the result back from the DSP's result aperture with an ordinary memory read.
5. Restore the original window.

The processing rate is fixed at **96 kHz** by the firmware's timing constant. The apparatus is safe and
repeatable; a power-cycle recovers the unit if a restore is ever missed. Each instruction's behaviour is
pinned by predicting an output offline from the open model and confirming the hardware agrees, or by
sweeping an operand to read off the function the silicon actually computes.

## Number format

Every operation works on one 32-bit word in the DSP's own near-fixed-point format: a **sign bit, a
2-bit exponent, and a 29-bit magnitude** (a block-float-like value = ±magnitude · 2^exponent). Two
consequences, both measured, shape every result below and the emulator that models them:

- **Arithmetic is exact, then truncated toward zero** at the finest exponent of the terms — so a fused
  multiply-add truncates *once*, where a separate multiply then add would truncate twice. (observed)
- **Overflow saturates, it does not wrap.** The representable magnitude tops out just below 512
  (511.99999905…); a result past that is clamped to the largest representable value, not folded modulo.
  (observed) The explicit range ops (saturate/wrap/fold) are separate shaping operations, not this
  ceiling.

## Unit classes

The DSP groups its work into a handful of **unit classes**, each a family of related operations
selected by small fields inside the instruction. The classes confirmed by measurement are:

- **Arithmetic (A)** — add, fused multiply-add and multiply-subtract, three-input add, reverse-subtract,
  register move, and a wide multi-input sum. These behave as named: the fused forms compute
  product-plus-accumulator in one step (truncated once, per the number format above).
- **Compare / select (B)** — minimum and maximum (and their negated variants), logical and arithmetic
  shifts, absolute value, a plus/minus select, and a group of **range operations**: saturate (hard
  clamp), wrap (modulo fold), triangle fold, and phase fold. These are the building blocks of
  oscillator and envelope shaping.
- **Multiply-accumulate (M)** — the core synthesis operation, with a **selector** (see below).
- **Conditional (C)** — run or suppress another unit in the same step based on a flag (see below).
- **Transfer (T)** — move values between registers and memory banks. Plain load/store, the indexed
  (runtime-addressed) read/write, and the native delay tap are confirmed; the indexed/paged *target
  aperture* per program is the one transfer detail not yet fully pinned (see "Open frontier").

## The multiply-accumulate selector

The M class is the heart of the voice engine, and a few selector bits decide what it computes in one
step:

- A **product gate** decides whether the `x · y` product term is included at all. With it clear, the
  unit sums its remaining inputs (`x + z + w`); with it set, it computes `x · y + z + w`. This resolves
  a point the open model had left ambiguous — the product is **gated, not always present**.
- A **sign** bit negates the product (`± x · y`).
- A **coefficient path** adds an optional third scaled term `C · z`, where `C` is taken from a control
  field's register.
- Individual accumulator inputs can be **negated** independently.

Together these give the signed multiply-accumulate-with-coefficient that a subtractive/FM voice needs.

## Conditional execution

The DSP can run or skip a unit within a single instruction step:

- A **compare** operation sums (or differences) two inputs and latches condition flags — zero, sign, and
  an overflow/large-magnitude flag.
- A later **conditional** packet names a flag test and two unit slots: if the condition holds it runs one
  slot, otherwise the other. This is how the engine branches without a program counter jump.
- There is a fixed **latch delay**: the flags settle a couple of steps after the compare, so a conditional
  that depends on them must sit far enough behind. Measured directly: with the same compare and the same
  condition, flipping only the compared value flips whether a store runs — exactly the model's predicted
  suppress/run behaviour.

## A reciprocal step

One arithmetic variant performs a **Newton-Raphson reciprocal iteration** — the `x · (2 − x · y)`
refinement step for `1 / y` — as three coupled writes in a single instruction. This is how the engine
divides without a divide unit.

## Where the silicon diverges from the open model

The independent open model of this silicon is **substantially correct** — most variants predicted its
output exactly on the first try. A few genuine divergences were pinned on hardware:

- **Operand roles transposed.** For the absolute-value forms, the two source-operand roles are swapped
  relative to the model.
- **A "complement" is bitwise, not arithmetic.** One operation the model read as arithmetic negation is
  in fact a **bitwise one's-complement** (invert all bits). Confirmed across several inputs.
- **Special transfer modes are not plain moves.** A few transfer sub-modes that the model treats as plain
  register/memory access behave differently on the chip.

These are the kind of small, local corrections expected when validating a cross-product model against the
exact part; the overall structure held up well.

## The native delay tap

The DSP has a **native delay-tap** operation that reads the engine's delay ring directly. We sealed
its behaviour on hardware by preloading the delay ring with a known ramp (through the firmware's own
ring accessor) and reading back what the tap returns:

- The tap returns the ring sample at the **integer part** of the tap address — a single raw sample,
  **bit-exact**, with **no hardware interpolation** of its own. A tap at address 10.5 returns ring
  entry 10; a tap at 100.75 returns entry 100. (observed)
- It is driven by a companion **ring-address** step that advances an address and wraps it to the ring
  length (a modulo over the ring size), so successive taps walk the ring correctly.

This fits the separately [measured stock delay](delay-interpolation.md): since the hardware tap is a
plain integer fetch, the sub-sample **linear blend** the stock delay exhibits is done *in the program*
(two taps and a weighted mix), not by the tap instruction. The toolkit models the tap and its
ring-address companion as first-class operations so a voice can express a native delay line; see the
[toolkit](../../dsp/toolkit.md).

## Open frontier

Two areas are measured but **not resolved**, and are the honest edge of what this method reaches without
more static work:

- **One additive variant carries a fixed bias.** It computes input-plus-operand with exactly unit gain,
  but with a small constant offset of unknown origin, and two of its sub-forms differ by a rounding step.
  Its clean role is not yet named.
- **The indexed and paged transfer forms** write a different memory aperture than the plain load/store,
  depending on page registers set earlier. The loader's aperture map (see
  [DSP program runtime](dsp-runtime.md)) now names most of these windows, but which one a given paged
  transfer lands in, in a given program, is not yet fully pinned.

Neither gap touches the arithmetic, compare, multiply-accumulate or conditional behaviour above, which is
the part that matters for understanding and eventually re-creating voices.

## Why this matters

The per-opcode semantics live only in the DSP core's own decoder — never in the ARM firmware image (see
[open-questions](../open-questions.md)). Recovering them by measurement is what turns "there is a DSP in
here" into "here is what its instructions compute", which is the groundwork any custom synthesis engine on
this silicon would stand on. The same measure-on-hardware approach was used by the earlier Roland
SYSTEM-1/8 reverse-engineering effort on the same DSP family before it built its own engines.
