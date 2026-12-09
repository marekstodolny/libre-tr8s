---
title: Roadmap & status
summary: What the DSP toolkit has built and hardware-confirmed, what is deferred and why, and the project's standing ceiling — honestly, so the edge between done and not-done is clear.
status: draft
parent: DSP
nav_order: 5
---

# Roadmap & status

An honest ledger of what the toolkit does, what is left, and what it will never do. For the stage-by-
stage description of what is built, see [the toolkit](toolkit.md).

## Done and hardware-confirmed

- **Raw codec, primitives, IR, optimizer, scheduler/allocator, assembler, emulator, independent
  disassembler, Python front end** — the full pipeline, end to end, with the bit-exact
  [seal](toolkit.md#the-seal).
- **Single-operation arithmetic**, confirmed bit-for-bit on silicon: add, reverse-subtract, the exact
  multiply, the fused multiply-add family, three-input sum, min/max/abs/clamp, wrap and triangle fold.
- **Multi-operation operations** the chip delivers only inside packets: conditional **select**, the
  coefficient multiply-accumulate (**cmac**), the **Newton-Raphson reciprocal** step.
- **Slot-free packing**: two independent arithmetic ops ("AA"), and an arithmetic op with a min/max op
  ("AB"), both parallel-commit-confirmed on hardware.
- **Register spilling** to state-cell scratch, lifting the register-count ceiling on a voice.
- **Filter blocks and design**: one-pole low/high-pass, DC blocker, FIR, biquad, one-sample delay, with
  a bilinear-transform coefficient designer.
- **Runtime-indexed memory → wavetable lookup**: `wavetable(table, phase)` and a wavetable-oscillator
  voice, sealed bit-exact and confirmed on a real unit (write-then-read round-trip, and two indices
  reading back their own values, so the address tracks the phase register — not an aliased cell).
- A **hardware re-check of the feedback path** that corrected the generated code to use the separate
  state port, confirmed running bit-identical to the emulator on a real unit.

## Deferred — and why

These are understood but not shipped, each for a concrete reason, not merely unfinished:

1. **General multi-unit packing** (the big remaining subsystem). Beyond the slot-free AA/AB forms, a
   packet whose second op needs an **immediate** or a compare/multiply operand must carry that operand
   in a **slot-array bit-stream** appended to the packet — a small constraint-layout encoder (the
   layout is specified by [`roland-plugout-reveng`](../similar-projects.md); see [prior work &amp;
   credit](index.md#prior-work-and-credit)). It is **additive**, not a rewrite: a new slot allocator
   plus extensions to the assembler and disassembler; the emulator, IR and semantics are untouched. Its
   payoff is **density → headroom** (fewer packets per sample means more voices, higher rates, or more
   processing per voice, and larger patches fit the install window). Nothing built so far strains those
   limits, so it is best done **demand-driven** — the first voice that overflows the window or the
   cycle budget is its natural test case. The correctness risk is real: the [seal](toolkit.md#the-seal)
   cannot catch a wrongly-packed dependent pair, so it needs careful hardware-reasoned independence
   guards.
2. **Modulated delay (`tapreq`)** — the native fractional-delay read. Its multi-tap result behaviour
   must be **measured on silicon** before it can be encoded; building it on a guess is refused. A ring-
   buffer delay built on the already-sealed indexed-memory ops is the fallback once the tap semantics
   are pinned.
3. **Multiple wavetables in one program** — the indexed transfer addresses a single bank, so today a
   program uses one wavetable (the assembler **rejects a second loudly** rather than miscompile).
   Packing several tables into that bank at distinct offsets is a follow-up.
4. **Remaining bit/shape operations** (negate, shift, exponent-extract) — low value, and a couple of
   shaping encodings need **re-measurement** before they are trustworthy. Reverse-subtract already
   covers negation.

## Future — bigger bets (not scheduled)

Higher-level authoring front ends, each lowering into the same IR: **FAUST**, **Cmajor**, **Vult**, a
bespoke language, or an **LLVM backend**. And a **Rust / WebAssembly port + browser playground** — the
"for people" delivery, where the whole compiler and emulator run in a web page: write a voice, hear it,
get the microcode, with no install. All deferred until the core is proven and a need appears.

## The ceiling (what this never does)

The toolkit's output is **microcode and simulations of your own voices**. It will never carry:

- the firmware decryption key or method,
- any Roland firmware or factory-microcode bytes, or a re-encryptor,
- a flasher.

Getting a finished program onto a physical unit is a separate, owner-run concern (see [safety
model](../concepts/safety-model.md) and [scope &amp; ceiling](../concepts/scope-and-ceiling.md)). What a
person does with their own unit is their own business and is not part of this tool.
