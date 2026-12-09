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
- **Packet packing**: two independent arithmetic ops ("AA"), an arithmetic op with a min/max op ("AB"),
  an arithmetic op beside a slot-reference transfer ("AT"), and a constant folded into a co-packed op's
  immediate ("immediate overlay") — all parallel-commit-confirmed on hardware. The two-transfer slot-
  array shape (TTRR) is encoded and sealed but refuted on the unit (hardware shares one store-data
  register across two stores — an emulator divergence), so it is gated off.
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

1. **General multi-unit packing** — *mostly shipped.* Beyond the slot-free AA/AB forms, a packet whose
   second op needs an **immediate** or whose transfer names its data address through a **slot-array
   reference** is now encoded, decoded and sealed: a slot-array model plus assembler and disassembler
   extensions (the layout is specified by [`roland-plugout-reveng`](../similar-projects.md); see [prior
   work &amp; credit](index.md#prior-work-and-credit)). The **AT** (arithmetic + reference transfer) and
   **immediate-overlay** shapes are **hardware-confirmed** to commit in parallel and are enabled; the
   payoff is **density → headroom** (fewer packets per sample → more voices, higher rates, or more
   processing per voice). The **two-transfer TTRR** shape (two slot-reference transfers in one packet)
   is fully encoded and sealed offline but was **refuted on the unit** by a dedicated campaign and stays
   gated off: measuring two independent stores sharing a packet (each routed through a scratch cell and
   read back through the chip's own load) showed each store reaches its correct address but **both store
   the same value** — the hardware shares one store-data register-select across the two transfers, where
   the emulator models them as independent. An **emulator-vs-hardware divergence**, not an encoding gap;
   two independent stores are emitted as two single-transfer packets instead. The [seal](toolkit.md#the-seal)
   cannot catch this (it is bit-exact against the emulator, which is the side that diverges), which is
   why hardware measurement, not the seal, settled it.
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
