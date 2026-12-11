---
title: Instruction set
summary: The DSP's operation classes and what each computes, as the toolkit models them bit-for-bit, and how each was pinned to silicon. The exact per-opcode encodings live in the toolkit source; the measured-behaviour evidence note carries the hardware record.
status: draft
parent: DSP
nav_order: 2
---

# Instruction set

This page is the toolkit's view of what the DSP's instructions **compute**. It mirrors the
hardware-measured [DSP instruction set — measured behaviour](../analysis/internals/dsp-instruction-set.md)
evidence note; read that for the measurement method and the precise findings. The exact word encodings
are in the toolkit's assembler and disassembler ([`src/dsp/asm.py`, `src/dsp/disasm.py`](toolkit.md)) —
they are public in the code, and deliberately not re-tabulated as prose here.

Every operation below is modelled in the toolkit as a **primitive** over the raw 32-bit word
representation, and every primitive's result is checked against the hardware or against the independent
open model of the silicon (`roland-plugout-reveng` and `RolandRevEng` — see [prior work &amp;
credit](index.md#prior-work-and-credit)). The correctness contract is the [**seal**](toolkit.md#the-seal): the
assembler's own output, read back by an independent decoder and emulated, matches the emulator run
directly — so the encoding has behavioural ground truth.

## Arithmetic (A class)

Single-word operations on register operands:

- **add**, **reverse-subtract** (`rY − rX`), **multiply** — the multiply is the exact integer product
  of the two raw operands, truncated once (confirmed bit-for-bit on hardware; a round of hardware
  re-checking corrected an earlier rounding assumption here).
- **Fused multiply-add family** — `x·y + d` (`macd`), `x·d + y` (`fmad`), `−x·d + y` (`fmsd`): one
  multiply plus an accumulator, truncated **once**. This differs from a multiply op followed by an add
  op, which truncates twice — so the toolkit keeps the fused forms as distinct primitives.
- **Three-input sum** (`sum3`) — `x + y + z`, exact then truncated once.
- **Newton-Raphson reciprocal step** — the `x·(2 − x·y)` refinement for `1/y`, as three coupled writes
  in one instruction. This is how the engine divides without a divide unit.

## Compare and shape (B class)

- **minimum / maximum** — single-word, register operands; these pack alongside an arithmetic op.
- **absolute value**, and the **range-shaping** operations: **saturate** (hard clamp to ±1), **wrap**
  (modulo fold into [−1, 1)), **triangle fold**. These are the oscillator- and envelope-shaping
  building blocks; `wrap` is the phasor's heart.
- **Shifts** — `shl` / `shr` / `shrn` (power-of-two scale by a 4-bit immediate; the ISA has no
  register-variable barrel shift) and **exponent-extract** `frexp` (`x = mantissa·2^exponent`, mantissa
  in [0.5, 1), a two-output op). Both **hardware-confirmed bit-exact** on the 3.0e unit.
- **Ring-address** `f6c` — the delay tap's companion: advances a hidden ring address and wraps it modulo
  the ring length. Silicon-measured; see the native delay tap under *Transfer*.

## Multiply-accumulate (M class)

The core synthesis operation, `cmac` in the toolkit: `x·y + c·z`, a product plus a separately-scaled
coefficient term, summed and truncated once. Hardware measurement resolved a point the open model left
open — the **product term is gated** (it can be excluded, leaving a plain sum) and an optional
coefficient path adds the scaled third term. This is the signed multiply-accumulate-with-coefficient a
subtractive or FM voice needs.

## Conditional execution (C class)

A **compare** latches condition flags (zero, sign, overflow); a later **conditional** packet names a
flag test and two unit slots and runs one or suppresses the other — a branch with no program counter.
There is a fixed **latch delay** (the flags settle a couple of packets after the compare), which the
toolkit honours when it lowers a select. Modelled as a `select(a, b, t, f)` primitive: `(a ≠ b) ? t :
f`, lowered to the measured compare + latch + predicated-move sequence.

## Transfer and indexed memory (T class)

- **Load / store** — plain register ↔ memory moves on the output and state ports.
- **Set index register** (`hset`) — load a hidden index register h4–h7 from a data register (a runtime
  phase) or an immediate.
- **Indexed store / load** (`stidx` / `ldidx`) — `bank[floor(h6·16384) + Y] ↔ register`, the
  runtime-addressed access behind **wavetable lookup**. Sealed on a real unit (see
  [architecture](architecture.md#memory-feedback-state-output-and-indexed-banks)).
- **Native delay tap** (`tapreq`) — fetches the delay ring at the **integer part** of the tap address (a
  raw sample, no hardware interpolation of its own), paired with the `f6c` ring-address step. Sealed on a
  real unit by preloading the ring with a known ramp through the firmware's ring accessor and reading the
  tap back. The sub-sample blend a fractional delay needs is done in the program, not by this op (see the
  delay family in the [roadmap](roadmap.md) and [delay interpolation](../analysis/internals/delay-interpolation.md)).

## The open frontier

Every class above is modelled and sealed. What is left is deferred with reason, not guessed (the live
list lives in the [roadmap](roadmap.md)):

- **Other-bank (paged) transfers.** A transfer's reference carries the target bank in its top bits.
  **bank 5** (persistent memory, `0xA000` prefix) is already the toolkit's backing store — every output,
  state cell and register spill is a bank-5 store/load, **hardware-confirmed** on the unit (and
  re-confirmed by a direct store→load→store round-trip). The remaining banks are **not modelled, with
  reason, not merely deferred**: IOMD (`0x60nn`, output sink, not read back), MXM (`0x80nn`, inter-DSP
  bus, not kept to the next sample), the mailbox (`0x22nn`) and dt2 (`0x40nn`, the two-page delay-DMA
  window) have no observable, sealable behaviour inside a single isolated program — they only mean
  something in the live multi-DSP audio pipeline. The parameter bank (`0xC0nn`) is inferred, not
  measured. None blocks voice authoring.
- **One additive variant carries a fixed bias** (`A.addh`) — unit gain plus a small constant offset of
  unknown origin, with two sub-forms differing by a rounding step. Measured but its clean role is not yet
  named, so it is not surfaced as a primitive. See the evidence note's
  [open frontier](../analysis/internals/dsp-instruction-set.md).

None of these touch the arithmetic, compare/shape, multiply-accumulate, conditional, indexed-memory or
delay-tap behaviour the toolkit already builds on.
