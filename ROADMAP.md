# Roadmap

A living checklist — the high-level goals, a few just done, and things a contributor can pick up.
Deliberately minimal; for the full reasoning and evidence see
[docs/analysis/open-questions.md](docs/analysis/open-questions.md). Check a box when it lands and
move it up to **Done**. Two horizons: **near-term** (what we're doing now) and **longer-term**
(direction, not scheduled).

## Done

- [x] Offline half — file formats, export/import path, firmware data model: documented and
  reproduced in a function-level emulator
- [x] Byte-exact repack of a user-supplied update (no-change rebuild is identical)
- [x] Data-only change on a real unit — opened the hidden debug menu
- [x] **Code insertion on the live path runs on a unit** — a live USB-MIDI SysEx monitor:
  remote peek / poke / call of device memory ([how + pitfalls](docs/analysis/internals/sysex-live-roundtrip.md))
- [x] A **visual "hello world" by modifying the stock image** — `HELLO` drawn to the front-panel
  LCD by hooking the stock boot ([bare-metal guide](docs/guides/bare-metal-firmware.md))
- [x] A **"hello world" as a 100% custom image** — our own reset entry at `0x60000000`, no Roland
  code running; the same image boots **both encrypted and keyless** (running your own code needs no
  decryption key) ([bare-metal guide](docs/guides/bare-metal-firmware.md))
- [x] A **patch system** — a declarative pipeline (code-cave + re-pointed call, minimal-diff gate,
  emulate-first, container repack) that applies our changes to a user-supplied image; proven across
  the monitor, the debug-menu edit, and the graft-ladder features

## Near-term — in progress

- [ ] Ship the first real **bug fix or owner feature** on the unit
- [ ] Use the live monitor to settle open questions (reads/writes that used to need a flash dump)

## Near-term — DSP voice toolkit

The public host-side toolkit for authoring voices is **built and substantially complete** — see the
**[DSP section](docs/dsp/index.md)** for the full picture and **[DSP roadmap](docs/dsp/roadmap.md)**
for the authoritative status. Done and hardware-confirmed bit-exact: the whole pipeline (IR,
optimizer, scheduler/allocator with register spilling, assembler, emulator, independent disassembler,
Python front end), the single-operation arithmetic set, the multi-operation ops (conditional select,
coefficient multiply-accumulate, Newton reciprocal), packet packing (AA/AB + AT + immediate overlay),
filter blocks + biquad design, and **runtime-indexed memory with wavetable voices** (sealed on silicon).

What remains:

- [x] **General multi-unit packing** — a slot-array encoder for packets whose transfer names its data
  through a slot reference, or whose op folds in an immediate. Built, sealed, and (for the AT and
  immediate-overlay shapes) hardware-confirmed to commit in parallel; enabled. Payoff is density →
  headroom. The two-transfer **TTRR** shape is encoded, sealed and **hardware-confirmed** on the unit —
  both transfers in a packet commit their own value to their own cell (measured for the store and
  state-store port forms) — so it is **enabled** alongside AT and immediate overlay. An earlier apparent
  "collapse" was a probe bug (writing and reading cells through mismatched data ports), not silicon
- [x] **Ring-buffer delay** — `delay(x, delay_samples, max_delay=…)`, a fixed-tap delay line on the
  sealed indexed-memory ops: signed-phasor write pointer, read tap folded by `wrap` to (write−D) mod N,
  power-of-two buffer + half-slot bias for exact fixed-point addressing. Sealed; no new measurement.
- [x] **Modulated (runtime-variable) delay** — `delay_mod(x, delay_signal, max_delay)`, the tap moves
  with a runtime signal (chorus/flanger/pitch-mod). Same ring/phasor as `delay`, constant offset replaced
  by `delay_signal·step`; silicon floors the index so it's an integer-sample modulated delay, built only
  from already-sealed ops (no new ISA). Sealed. Sub-sample interpolation = separate refinement (needs an
  in-graph frac). The native hardware tap `tapreq` (+ confirmed ring-addr op `f6` = (rD+h4) mod 512) is
  deliberately NOT shipped: its interpolation is unconfirmable by safe means — `tapreq` no-ops in an
  isolated install (with/without diff changed nothing in dt2/bank0/bank5); it needs the live audio
  pipeline's ring state, outside the reversible install/restore envelope. No guessed encoding
- [x] **Multiple wavetables per program** — tables now share bank0 at distinct base offsets, the base
  folded into each read's index with one fused op (exact power-of-2 scaling, so bit-exact and sealed)
- [x] Bit/shape ops — composable `negate`/`scale_pow2`, AND native B-class `shl`/`shr`/`shrn`
  (rD=rX·2^k) **confirmed bit-exact on the 3.0e unit** (7/7 device words match) and sealed. Native
  `frexp` (mantissa·2^exp) also **bit-exact on silicon** and integrated at microcode level (asm/emu/
  disasm, sealed, 2-output like Newton); `Builder.frexp(a)` surfaces its two outputs via a new
  multi-output IR node, sealed bit-exact

## Near-term — help wanted (good pickups)

- [ ] Compare the firmware kernel with the published µT-Kernel 2.00.00 source — settles the
  "2.00.01" version-string question
- [~] Decode the 55-record DSP program-load array — where does it source its programs? *Partly: the
  CORE1 descriptor table maps `{src 0x60CFxxxx → dst 0x41xx0000}`; the stock programs are now
  live-readable from the DSP apertures on a running unit and decode through our ISA (see
  [DSP program runtime](docs/analysis/internals/dsp-runtime.md)). The cross-core delivery map still
  wants a full flash dump.*
- [ ] Derive the init-file 12-byte `+0x20` id algorithm (and test enforcement with a live write)
- [ ] Trace the panel sub-CPU's runtime data path to the main processor
- [ ] Is the ARM's second core (CORE1) released at all, or only its MIDI module dead? — a live
  read of CORE1 RAM would answer it
- [ ] Scan other firmware versions for a reachable set-time path

## Near-term — blocked / needs hardware

- [ ] Who enforces the `+0x50` image CRC at boot — needs a boot-ROM dump or a power-on trace
- [x] Which bytes are the DSP's *operational* program (in-image payloads vs. the external
  `0x10000000` region) — **answered**: the running programs are live-readable from the per-DSP
  apertures (`0x41x80000`) and, once the swapped-halfword framing is undone, decode as real VLIW
  microcode through our ISA; the application image leaves those regions zero-filled, so it is genuinely
  the runtime program (see [DSP program runtime](docs/analysis/internals/dsp-runtime.md))

## Longer-term (direction, not scheduled)

North star: a **custom-firmware system** for the TR-8S. Fully recreating the stock system is
impractical; the realistic path is **patches and extensions layered on the stock image** — keep what
Roland built, add our own code beside it.

- [ ] An **extension / feature / modding framework** — a repeatable layer above the patch system: a
  registry of safe code caves and re-pointable call sites, a minimal hook/dispatch convention, and a
  way to compose several extensions into one image. Inspired by existing homebrew / mod-loader
  approaches ([similar projects](docs/similar-projects.md)). The live monitor is the first extension
  to formalise into it.
- [ ] A publishable **debugger patch** — our inserted code shipped as a clean patch + applier that
  operate on a *decrypted* image the user supplies, producing a *plaintext* patched image. What
  ships: the patch, the applier, and bring-your-own-decrypted-image docs. What never ships: the
  decryption key or the encrypt step — the user re-encrypts and flashes on their own unit (see
  [PUBLISHING-POLICY.md](PUBLISHING-POLICY.md)). *Note: a **from-scratch** custom image needs no key
  at all — it ships as a plaintext (keyless) container and boots directly; only patching the stock
  encrypted image needs the user's own decrypted copy.*

## Hard wall (out of scope)

- Replacing the **BMC DSP** synthesis engine — its voice microcode is not in the ARM image, so the
  drum-synth core itself cannot be replaced. Everything the ARM controls is in scope; this one wall
  is not. See [scope and ceiling](docs/concepts/scope-and-ceiling.md).
