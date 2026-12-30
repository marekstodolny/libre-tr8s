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
are in the toolkit's assembler and disassembler ([`src/dsp/asm.py`, `src/dsp/disasm.py`](toolkit.md)),
and tabulated in [Word encodings](#word-encodings) below — they are facts about the silicon (see the
[publishing policy](../../PUBLISHING-POLICY.md)), the grammar of the instruction set, not Roland's own
programs.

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
- **Shifts** — `shl` / `shr` / `shrn` (power-of-two scale by a 4-bit immediate) and
  **exponent-extract** `frexp` (`x = mantissa·2^exponent`, mantissa in [0.5, 1), a two-output op). Both **hardware-confirmed bit-exact** on the 3.0e unit.
- **Shift by a register** — the `frexp` word with bit 3 of its `Y` field set appears to compute
  `x · 2^floor(rY)`, where `Y`'s low three bits name the register. **Inferred** from how v3.00's own
  programs use it, for example in the clap envelope and the bit crusher; not measured on a unit, and
  not in the toolkit.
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

## Word encodings

These are the 16-bit word sequences the toolkit emits and decodes, transcribed from
[`src/dsp/asm.py`](toolkit.md) (the source of truth). They are the grammar of the chip's instruction
set — facts about the silicon — not Roland's own programs.

**Conventions.** Words are 16-bit. A packet is a **header** word followed by its core word(s) and an
optional slot pool; `header = (class << 5) | length`, where *length* counts all words including the
header. `D` is the destination register (0–7); `X`, `Y`, `Z` source registers; `C` a coefficient
register; `cell` a memory-cell index; `h` a hidden index register (4–7); `K = floor(phase · 16384)`.
A register that is *written to memory* or used as a B-class / transfer destination appears in the top
nibble as `8 + reg`.

Ops marked **†** prepend an in-place copy word — `0x0902, (D<<12)|0x0040|src` — when the destination
and source registers differ (the fused MACs copy the accumulator into `D` the same way). Only the core
word is shown below.

A-class ALU — header `0x0902`, one core word:

```
add     0x0902, (D<<12)|0x0c00|(X<<6)|Y
rsub    0x0902, (D<<12)|0x0e00|(X<<6)|Y
mul     0x0902, (D<<12)|0x0400|(X<<6)|Y
sum3    0x0902, ((8+D)<<12)|(Z<<9)|(X<<6)|Y       # rX + rY + rZ
newton  0x0902, (D<<12)|0x0080|Y                  # writes rD, r(D+1), rY
macd †  0x0902, (D<<12)|0x0600|(X<<6)|Y           #  rX*rY + rD
fmad †  0x0902, (D<<12)|0x0800|(X<<6)|Y           #  rX*rD + rY
fmsd †  0x0902, (D<<12)|0x0a00|(X<<6)|Y           # -rX*rD + rY
```

B-class — header `0x0a02`, one core word:

```
min     0x0a02, ((8+D)<<12)|0x0000|(X<<6)|Y
max     0x0a02, ((8+D)<<12)|0x0400|(X<<6)|Y
wrap †  0x0a02, ((8+D)<<12)|0x0ee0|(0|D)
tri  †  0x0a02, ((8+D)<<12)|0x0ee0|(8|D)
abs  †  0x0a02, ((8+D)<<12)|0x0ed0|(0|D)
clamp†  0x0a02, ((8+D)<<12)|0x0ed0|(8|D)
frexp   0x0a02, ((8+D)<<12)|0x0c00|((X&7)<<6)|(Y&0xf)        # rD = mantissa, rY = exponent
shl  †  0x0a02, ((8+D)<<12)|0x0c00|((D&7)<<6)|(1<<4)|(Y&0xf)
shr  †  0x0a02, ((8+D)<<12)|0x0c00|((D&7)<<6)|(2<<4)|(Y&0xf)
shrn †  0x0a02, ((8+D)<<12)|0x0c00|((D&7)<<6)|(3<<4)|(Y&0xf)
f6c     0x0a02, ((8+D)<<12)|0x0f6c                           # rD <- (rD + h4) mod 512
```

M-class — header `0x0803`, two core words:

```
cmac    0x0803, (D<<12)|0x0800|(X<<6)|Y, (Z<<12)|(C<<6)      # rX*rY + rC*rZ
```

Transfer and immediate — header in the first column:

```
const        0x0904, (D<<12)|0x0070, (raw>>16)&0xffff, raw&0xffff   # raw = 32-bit encoded immediate
hset (reg)   0x0b02, (0x4000|((h-4)<<6))|X                          # h <- rX
hset (imm)   0x0b03, (0x4000|((h-4)<<6))|0x10, K&0xffff             # h <- K
ldidx        0x0c02, (D<<12)|0x0280|(Y&0xf)                         # rD <- bank0[floor(h6*16384)+Y]
stidx        0x0c02, ((8+X)<<12)|0x0280|(Y&0xf)                     # bank0[...] <- rX
tapreq       0x0c02, (R<<12)|0x0a90|(Y&0xf)                         # ring[floor(rR)] -> bank2[h5]
load         0x0c03, (D<<12)|0x0fe0, 0xa000|cell                   # output / data port
load_state   0x0c03, (D<<12)|0x0ff0, 0xa000|cell                   # feedback-state port
store        0x0c03, ((8+X)<<12)|0x0fe0, 0xa000|cell
store_state  0x0c03, ((8+X)<<12)|0x0ff0, 0xa000|cell
```

Multi-operation packet headers (two slots, parallel-commit; see [roadmap](roadmap.md) for which are
enabled):

```
AA    0x1503   two A-class core words
AB    0x1603   one A core word + one B core word          # 0x6303 is an equivalent measured header
AT    0x1804   A core word + transfer word + 1 ref slot
TTRR  0x1e05   two transfer words + 2 ref slots
CMP   0x1b03   compare core word + flag word              # the select lowering
COND  0x2d04   two predicated moves + condition word
```

The number format each word's values live in is described in the
[measured-behaviour note](../analysis/internals/dsp-instruction-set.md#number-format).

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
