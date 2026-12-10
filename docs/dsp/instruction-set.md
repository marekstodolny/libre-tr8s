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

## The open frontier

What is left is deferred rather than guessed (see [roadmap](roadmap.md)):

- **Delay-tap (`tapreq`)** — the native fractional-delay read. Deliberately not encoded: `tapreq` no-ops
  in an isolated monitor install (it depends on the live audio pipeline's per-sample ring state, so a
  with/without diff changes nothing in memory to seal against), and the no-guess rule bars writing an
  opcode we cannot seal. It is **not** a blocker for the delay feature: **modulated delay** ships as an
  integer-sample tap, and **fractional (sub-sample) delay** ships as `delay_mod_frac` — linear
  interpolation between the two straddling taps, with `frac(d)` recovered from an identity ramp read
  through the table indexer — both built only from already-sealed indexed-memory ops and sealed bit-exact,
  independent of the native tap. The native tap's *behaviour* is no longer open: it was **measured
  acoustically on a running unit** and **interpolates sub-sample, linearly** — the same `[1−f, f]` blend
  `delay_mod_frac` composes (see [delay interpolation](../analysis/internals/delay-interpolation.md)). So
  the composable family is now confirmed against the hardware, not just inferred.
- **Other-bank (paged) transfers.** A transfer's reference carries the target bank in its top bits.
  **bank 5** (persistent memory, `0xA000` prefix) is already the toolkit's backing store — every output,
  state cell and register spill is a bank-5 store/load, **hardware-confirmed** on the unit (and
  re-confirmed by a direct store→load→store round-trip). The remaining banks are **not modelled, with
  reason, not merely deferred**: IOMD (`0x60nn`, output sink, not read back), MXM (`0x80nn`, inter-DSP
  bus, not kept to the next sample), the mailbox (`0x22nn`) and dt2 (`0x40nn`, the two-page delay-DMA
  window) have no observable, sealable behaviour inside a single isolated program — they only mean
  something in the live multi-DSP audio pipeline. The parameter bank (`0xC0nn`) is inferred, not
  measured. None blocks voice authoring.

The **bit/shape operations** that used to sit here are now shipped: `negate`, the native shift ops
(`shl`/`shr`/`shrn`) and exponent-extract (`frexp`) are modelled, sealed, and **hardware-confirmed
bit-exact** on the 3.0e unit. None of the remaining gaps touch the arithmetic, compare,
multiply-accumulate, conditional or indexed-memory behaviour the toolkit already builds on.
