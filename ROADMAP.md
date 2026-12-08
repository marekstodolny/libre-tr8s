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

## Near-term — in progress

- [ ] Ship the first real **bug fix or owner feature** on the unit
- [ ] Use the live monitor to settle open questions (reads/writes that used to need a flash dump)
- [ ] A **patch system** — formalise applying our changes to a user-sourced image (the code-cave +
  re-pointed call + container repack we currently do by hand)
- [ ] A **"hello world" by modifying the original image** — the smallest visual / UI change, as the
  template a modify-the-stock-image feature copies

## Near-term — DSP voice framework

The public host-side toolchain for authoring voices
([direction](docs/concepts/dsp-voice-framework.md)). The single-operation arithmetic set is built
and hardware-confirmed bit-exact; what remains is structural, ranked (item 1 unblocks 2 and 3):

- [ ] **Multi-unit packet packing** — pack several unit slots into one packet (today: one op per
  packet). The core scheduling work, and the prerequisite for the two below
- [ ] **Conditional execution** — the conditional packet + flags model, plus the front-end design
  call for how a branch / select appears in the dataflow graph (shapes the public core — decided
  deliberately, built on a branch, reviewed before it lands)
- [ ] **Coefficient multiply-accumulate** — a product plus a separately-scaled term in one packet;
  needs a short hardware-measurement campaign for the coefficient encoding, then folds in once
  packing exists
- [ ] **Reciprocal step** (Newton-Raphson) — a multi-output op; small emulator change
- [ ] **Transfer / special forms** — still unmapped; needs more analysis of the on-device transfer
  path before the behaviour can be measured
- [ ] Remaining bit/shape ops (negate, shift, exponent-extract) — low value, not blocking
  (reverse-subtract already covers negation; a couple of shaping encodings need re-measuring)

## Near-term — help wanted (good pickups)

- [ ] Compare the firmware kernel with the published µT-Kernel 2.00.00 source — settles the
  "2.00.01" version-string question
- [ ] Decode the 55-record DSP program-load array — where does it source its programs?
- [ ] Derive the init-file 12-byte `+0x20` id algorithm (and test enforcement with a live write)
- [ ] Trace the panel sub-CPU's runtime data path to the main processor
- [ ] Is the ARM's second core (CORE1) released at all, or only its MIDI module dead? — a live
  read of CORE1 RAM would answer it
- [ ] Scan other firmware versions for a reachable set-time path

## Near-term — blocked / needs hardware

- [ ] Who enforces the `+0x50` image CRC at boot — needs a boot-ROM dump or a power-on trace
- [ ] Which bytes are the DSP's *operational* program (in-image payloads vs. the external
  `0x10000000` region) — needs a live read/dump + decode

## Longer-term (direction, not scheduled)

North star: a **custom-firmware system** for the TR-8S. Fully recreating the stock system is
impractical; the realistic path is **patches and extensions layered on the stock image** — keep what
Roland built, add our own code beside it.

- [ ] An **extension / feature / modding framework** — a repeatable layer above the patch system: a
  registry of safe code caves and re-pointable call sites, a minimal hook/dispatch convention, and a
  way to compose several extensions into one image. Inspired by existing homebrew / mod-loader
  approaches ([similar projects](docs/similar-projects.md)). The live monitor is the first extension
  to formalise into it.
- [ ] A **"hello world" as a 100% custom image** — a minimal, fully-custom bootable image (not a
  patch of the stock one): the stepping stone toward the full system below.
- [ ] A publishable **debugger patch** — our inserted code shipped as a clean patch + applier that
  operate on a *decrypted* image the user supplies, producing a *plaintext* patched image. What
  ships: the patch, the applier, and bring-your-own-decrypted-image docs. What never ships: the
  decryption key or the encrypt step — the user re-encrypts and flashes on their own unit (see
  [PUBLISHING-POLICY.md](PUBLISHING-POLICY.md)).

## Hard wall (out of scope)

- Replacing the **BMC DSP** synthesis engine — its voice microcode is not in the ARM image, so the
  drum-synth core itself cannot be replaced. Everything the ARM controls is in scope; this one wall
  is not. See [scope and ceiling](docs/concepts/scope-and-ceiling.md).
