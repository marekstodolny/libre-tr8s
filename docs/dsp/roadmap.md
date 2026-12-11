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
  array shape (TTRR) is encoded, sealed and hardware-confirmed on the unit (both transfers commit to
  their own cell), so it is enabled.
- **Register spilling** to state-cell scratch, lifting the register-count ceiling on a voice.
- **Filter blocks and design**: one-pole low/high-pass, DC blocker, FIR, biquad, one-sample delay, with
  a bilinear-transform coefficient designer.
- **Runtime-indexed memory → wavetable lookup**: `wavetable(table, phase)` and a wavetable-oscillator
  voice, sealed bit-exact and confirmed on a real unit (write-then-read round-trip, and two indices
  reading back their own values, so the address tracks the phase register — not an aliased cell).
- A **hardware re-check of the feedback path** that corrected the generated code to use the separate
  state port, confirmed running bit-identical to the emulator on a real unit.
- **Delay family**, on the sealed indexed-memory ring: fixed `delay`, **integer-sample `delay_mod`**
  (runtime-variable / modulated delay), **fractional `delay_mod_frac`** (sub-sample linear interpolation,
  `frac(d)` from an identity ramp), and `comb` / `allpass` reverb primitives — all sealed bit-exact,
  no new silicon measurement needed.
- **Native bit/shape ops**, confirmed bit-exact on the 3.0e unit: `negate` and `scale_pow2`, the B-class
  shifts `shl` / `shr` / `shrn`, and the exponent-extract `frexp` (two-output, microcode-level).

## Shipped — the once-deferred list, and how

These were the deferred items; all four are now shipped and (where silicon was involved)
hardware-confirmed. Each entry keeps the reason it was held back and how it was closed. The native
`tapreq` tap, once deferred, is now **sealed on silicon and built into the toolchain** (item 2). One
piece stays deferred for a concrete reason, not merely unfinished: the **pipeline-only banks** (IOMD,
MXM, the mailbox and the dt2 delay-DMA window — no sealable behaviour in an isolated program; bank 5
persistent memory is already the shipped, hardware-confirmed backing store). The no-guess rule holds
throughout — nothing here was encoded unmeasured.

1. **Pairwise packet packing** — *shipped, pairwise.* The packer fuses adjacent-hoistable ops into
   one packet for four confirmed two-slot shapes: **AA/AB** (two A-class ops), **AT** (A-class op +
   slot-reference transfer), **TTRR** (two transfers), and **immediate-overlay** (constant + A-op).
   It does **not** yet pack three or more units into a packet, nor fuse a MAC or a conditional with a
   neighbour — see the "Open edges" section for that remaining, more general packing. Beyond the slot-free AA/AB forms, a packet whose
   second op needs an **immediate** or whose transfer names its data address through a **slot-array
   reference** is now encoded, decoded and sealed: a slot-array model plus assembler and disassembler
   extensions (the layout is specified by [`roland-plugout-reveng`](../similar-projects.md); see [prior
   work &amp; credit](index.md#prior-work-and-credit)). The **AT** (arithmetic + reference transfer) and
   **immediate-overlay** shapes are **hardware-confirmed** to commit in parallel and are enabled; the
   payoff is **density → headroom** (fewer packets per sample → more voices, higher rates, or more
   processing per voice). The **two-transfer TTRR** shape (two slot-reference transfers in one packet)
   is encoded, sealed and now **hardware-confirmed** on the unit: both transfers in a packet commit their
   own value to their own cell (measured for both the store and the state-store port forms). An earlier
   campaign appeared to show a collapse onto one value — a **probe bug**, not silicon: it wrote cells
   through one data port but read them back through a different one, so the readback never observed the
   stored cells. Pairing the ports resolved it. TTRR is therefore **enabled** alongside AT and immediate
   overlay (`allow_ttrr=False` still forces two single-transfer packets), guarded by the register- and
   alias-independence checks the [seal](toolkit.md#the-seal) cannot provide.
2. **Ring-buffer delay** — *shipped.* `delay(x, delay_samples, max_delay=…)` is a fixed-tap delay line
   built entirely on already-sealed, hardware-confirmed ops: a bank0 ring buffer, a signed-phasor write
   pointer stepping one slot per tick (the DSP's native `wrap` folds to [-1, 1), so the pointer is a
   signed phasor remapped exactly as the wavetable voice remaps its phase), and a read tap at a constant
   phase offset that `wrap` folds to (write − D) mod N. The buffer is a power of two so the step and the
   tap offset are exact in the fixed-point grid, and a half-slot bias keeps the on-a-boundary pointer off
   the floor edge. Sealed bit-exact; no new silicon measurement needed.

   **Modulated (runtime-variable) delay** — *shipped too.* `delay_mod(x, delay_signal, max_delay)` moves
   the tap with a runtime signal: the same ring and phasor, with the constant offset replaced by
   `delay_signal · step`, so the read phase `wrap(p − d·step)` lands `d` slots behind each tick with `d`
   supplied live. The silicon floors the ring index, so the tap snaps to the nearest whole slot — an
   *integer*-sample modulated delay (chorus/flanger/pitch-mod), built only from already-sealed ops, no new
   ISA.

   **Fractional (sub-sample) modulated delay** — *shipped.* `delay_mod_frac(x, delay_signal, max_delay)`
   adds linear interpolation: `y = x[n−⌊d⌋] + f·(x[n−⌊d⌋−1] − x[n−⌊d⌋])` with `f = d − ⌊d⌋`, a 2-tap
   `[1−f, f]` blend of the two integer taps straddling `d`, so the tap moves *smoothly* (continuous pitch
   shift). The in-graph `frac(d)` is recovered exactly from an **identity ramp** (`ramp[k]=k`) read through
   the *table* indexer — whose index is a true floor (no half-slot bias) — giving `⌊d⌋`; `f` is then
   `d − ⌊d⌋`, and the two taps are ordinary integer-delay ring reads. Built only from already-sealed ops,
   sealed bit-exact, and checked against a float linear-interpolation reference. It is independent of any
   native fractional-tap instruction. The ramp stores slot numbers as values, so the ring is capped at 512
   slots (max_delay ≲ 510) — ample for modulation effects.

   **Native hardware delay-tap `tapreq`** — *now shipped and sealed.* The op was long deferred because it
   no-ops in an isolated monitor install (it reads the running pipeline's delay ring, so a plain
   with/without differential sees nothing). It was sealed by **preloading that ring** with a known ramp
   through the firmware's own ring accessor and reading the tap back: the tap returns the ring sample at
   the **integer part** of the tap address — a raw sample, **bit-exact**, with **no hardware
   interpolation** — paired with its ring-address wrap companion. It is now encoded, decoded by the
   independent disassembler, and round-trip + silicon-match tested in the toolchain. Because the hardware
   tap is a plain integer fetch, the sub-sample blend stays a program-level job — which the composable
   `delay_mod_frac` already provides. That composition was *also* confirmed acoustically: the stock
   delay's interpolation, characterised from the audio output, **interpolates sub-sample, linearly** — the
   same `[1−f, f]` 2-tap blend. Two independent methods on a 3.0e unit agree (see
   [the measurement write-up](../analysis/internals/delay-interpolation.md)): a tempo-swept delay tracks the
   exact fractional sample count with a residual of ~0.01 sample (≈27× tighter than integer-sample rounding
   would give), and an impulse's echo is a 2-tap linear blend (not a single integer tap, and not cubic) at
   two different delays. So the composable `delay` / `delay_mod` / `delay_mod_frac` family matches the native
   behaviour, now confirmed rather than assumed. (`max_delay` sizes the ring in all three.)

   **Reverb primitives** — *shipped.* `comb(x, D, feedback)` (feedback comb, echo train at D/2D/3D…) and
   `allpass(x, D, feedback)` (Schroeder diffuser, flat magnitude) complete the delay family on the same
   sealed ring: a Schroeder/Freeverb reverb is now expressible as a composition of these. All read the
   output/`w` history before writing, so there is no same-tick loop; all sealed bit-exact.
3. **Multiple wavetables in one program** — *done.* The indexed transfer addresses a single bank
   (bank0, no bank field), so tables now **share bank0 at distinct base offsets**: each `wavetable()`
   appends its samples and folds its base into the read's index with one fused op (exact power-of-two
   scaling, so bit-exact and sealed). A single-table program is unchanged. A hand-built program naming
   two *different* indexed banks is still refused rather than miscompiled.
4. **Bit/shape operations** — *shipped and hardware-confirmed.* Two layers: the composable `negate(x)`
   (one reverse-subtract) and `scale_pow2(x, k)` (power-of-two scaling from measured arithmetic); and the
   **native B-class shift ops** `shl`/`shr`/`shrn` (rD = rX·2^k, one 16-bit packet), confirmed
   **bit-exact on the 3.0e unit** (device word == toolkit word, 7/7 vectors) and sealed. The shift amount
   is a 4-bit immediate (the ISA has no register-variable barrel shift). The native **exponent-extract
   `frexp`** (x = mantissa·2^exponent, mantissa ∈ [0.5, 1)) is likewise **confirmed bit-exact** on the
   unit — both the mantissa and the exponent word match `math.frexp` and the device read-back — and is
   integrated at the microcode level (assembler, emulator, independent disassembler, sealed), a two-output
   op like the Newton step. Its front-end surface is now shipped too — `Builder.frexp(a)` returns
   `(mantissa, exponent)`, carried by a new multi-output dataflow node (one producer + two projections)
   that also lays the pattern for surfacing `newton`; sealed bit-exact. No guessed encodings — every op
   here was read back from silicon.

## Future — bigger bets (not scheduled)

Higher-level authoring front ends, each lowering into the same IR: **FAUST**, **Cmajor**, **Vult**, a
bespoke language, or an **LLVM backend**. And a **Rust / WebAssembly port + browser playground** — the
"for people" delivery, where the whole compiler and emulator run in a web page: write a voice, hear it,
get the microcode, with no install. All deferred until the core is proven and a need appears.

## Open edges (small, unscheduled)

The core is proven; these are the loose ends — none blocks use of the toolkit, and each is parked
for a concrete reason rather than merely unfinished. They live in the evidence notes; listed here so
the edge between done and not-done stays visible.

- **General (3+ slot, heterogeneous) packet packing.** The packer is pairwise: it fuses at most two
   ops, over the four confirmed shapes (AA/AB, AT, TTRR, immediate-overlay). A real BMC packet can
   dispatch more slots in one tick (arithmetic + MAC + transfer + conditional together), and the
   current scheduler never packs three or more, never fuses a MAC with a neighbour, and treats a
   conditional/select as a hoist barrier (forced single, with a reserved scratch register). Closing
   this needs the pairwise packer replaced by a real multi-slot bin-packer **and** the MAC- and
   conditional-in-parallel commit behaviour measured on silicon first (the seal cannot cover what is
   unmeasured). The payoff is more density → headroom (more voices / higher rates per program).
   See [toolkit → scheduler](toolkit.md).
- **The `A.addh` additive variant's role.** It computes input-plus-operand at unit gain but with a
  small unexplained constant bias, and two sub-forms differ by a rounding step. Its clean use is not
  yet named, so it is not surfaced in the front end. Needs more hardware probing.
  See [instruction set → open frontier](../analysis/internals/dsp-instruction-set.md).
- **Indexed/paged transfer target per program.** The indexed and paged transfer forms write a
  different aperture than the plain load/store, selected by page registers set earlier. The loader's
  aperture map now names most windows; which one a *given* paged transfer lands in, in a given
  program, is not fully pinned. This is also why a program naming two different indexed banks is
  refused rather than miscompiled. See [instruction set](../analysis/internals/dsp-instruction-set.md).
- **Pipeline-only banks (IOMD, MXM, the mailbox, the dt2 delay-DMA window).** No sealable behaviour
  in an isolated program — they only do their work inside the running engine — so they stay out of the
  sealed primitive set. Bank-5 persistent memory is already the shipped, hardware-confirmed backing
  store, so this blocks nothing.
- **The DAC serial slot and per-engine main-out (hardware read).** Audio leaves the DSP over serial
  ports routed to the DAC in hardware; which SIO slot the codec locks to, where the final gain/limit
  sits, and which engine's frame is the main-out pair are not decidable from the memory views we have.
  Each needs a hardware read of the serial-transmit side during playback.
  See [DSP audio output path](../analysis/internals/dsp-audio-output.md) and
  [on-device DSP probing](../analysis/internals/on-device-dsp-probing.md).

## The ceiling (what this never does)

The toolkit's output is **microcode and simulations of your own voices**. It will never carry:

- the firmware decryption key or method,
- any Roland firmware or factory-microcode bytes, or a re-encryptor,
- a flasher.

Getting a finished program onto a physical unit is a separate, owner-run concern (see [safety
model](../concepts/safety-model.md) and [scope &amp; ceiling](../concepts/scope-and-ceiling.md)). What a
person does with their own unit is their own business and is not part of this tool.
