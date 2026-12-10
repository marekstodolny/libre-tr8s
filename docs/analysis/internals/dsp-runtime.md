---
title: DSP program runtime
summary: "How the TR-8S loads and runs its BMC DSP programs — where the program image lives (and why it is not in the application update), how voice and effect parameters reach the DSP, and the one substitution path that needs no new firmware delivery."
status: draft
sources:
  - our static analysis of the v3.00 application image (CORE0 main, 0x60000000–0x6026afc0)
  - cross-reference to the same-silicon SYSTEM-8 DSP documentation (BMC DSP, by analogy)
  - the plaintext init-parameter container shipped with the update (data model)
parent: Internals
grand_parent: Analysis
nav_order: 22
---

# DSP program runtime

The TR-8S synthesis and effects run on a cluster of **BMC DSP** cores driven by the main ARM
application. This page maps how a DSP *program* (the fixed microcode that implements a voice or an
effect — the thing our [DSP instruction set](dsp-instruction-set.md) describes) is loaded and
parameterised at runtime, and what that implies for running a program of one's own. It is a map of
the path, not a recipe; several links in it live in firmware we do not have and are marked as such.

## Where the DSP program image lives

**Not in the application update.** The decrypted application image is the CORE0 main program only.
The update package carries the application and an init-parameter blob and **no DSP firmware at all**:
the DSP program image and its loader are a separate on-device component (the "C1" side — the DSP
cluster's own program memory, staged from device flash and TCM, not from the update container).

This is an important correction to the intuition that "the DSP program ships in the image." It does
ship *on the device* (it is not streamed from the external wave/sample storage), but it is **not**
part of any update file we can currently rebuild. The application image's own boot scatter-load table
even leaves the window where the DSP source blocks would live as zero-filled BSS — it is populated at
runtime from the separate component, not by the application image.

- **observed:** the application image contains the DSP driver's diagnostic strings
  (`CORE1_DSPEnable`, `VerifyProg`, `VerifyDrProg`) as unreferenced rodata — no code in the
  application points at them. The loader that uses them is in the DSP-side image, not here.
- **inferred (from the same-silicon sibling):** at boot the loader copies each program block into a
  per-DSP **program aperture** and verifies it by read-back (copy-then-compare); a per-DSP control
  block page-maps the program and an enable step starts the cores. Effects and some voices are
  **slot programs** appended per patch, implying a base load at boot plus per-kit (re)loads.
- **unknown:** the exact TR-8S descriptor-table contents, the loader code, and whether programs are
  re-loaded on every kit change or only at boot — all in the DSP-side image we do not have.

## How parameters reach the DSP

There are two distinct layers, and only the second one actually drives the hardware.

1. **The stored data model** (kit/instrument parameters) is *display and storage only*. The kit's
   per-instrument parameter fields (tune, decay, level, gain, pan, the reverb/delay sends, the LFO
   fields, and the model control knobs) are read only by the record serializer, the exporter, and
   the on-screen value formatter. No "apply this kit to the DSP" routine is reachable from them. See
   [parameters](parameters.md) and [preset loading](preset-loading.md).

2. **The live voice-descriptor path** is the DSP driver (`bmc_dsp_drv` in the application image). It
   writes voice descriptors through the DSP **system/DMA control block** at `0x41100000`. For a
   sample voice it pushes the wave-memory pointer set — address, size, start, end, end-max, the
   pitch/sampling increment, and gain — taken from the resident PCM record table. Refill/IRQ status
   is read back from the same control block and dispatched to callbacks in RAM. This is the same
   descriptor set documented in [sample playback](sample-playback.md); this page's addition is that
   the DSP driver is the writer and `0x41100000` is the port.

Per-tick coefficient and level updates (the numbers that change while a note sustains) are written to
the DSP's parameter/envelope aperture by analogy with the sibling silicon; the exact
setter-to-offset map inside the driver is **not yet pinned** (the driver's code region is interleaved
with a source-filename string pool that defeats a straight linear read, so it needs a
function-boundary pass). Marked unknown rather than guessed.

## The audio path, end to end

Sequencer step or note-on → the kit's instrument selects a **tone id** → the tone resolves to a PCM
record (for sample voices) or a named DSP program (for synth voices) → the DSP driver writes the
voice slot through `0x41100000` → the DSP fetches the wave data, interpolates for pitch, loops on the
start/end points, applies gain and mixes → a DMA descriptor moves the mix buffer to the serial-audio
FIFO → the codec/DAC. Audio runs at 96 kHz; each DSP program runs once per sample. The
[RTOS tasks](rtos-tasks.md) page covers which task drives this.

**Effects are DSP programs selected per kit.** The application image carries a pool of DSP program
*names* — including the delay family we studied (the `Dly…` programs), a compressor, a side-chain,
and a mixer — but the pool is a symbol table only: nothing in the application image indexes it, and
its paired address arrays point into the DSP-side space. By the sibling's wiring, the effect programs
occupy the later DSP cores in the chain and are bound per kit; the exact TR-8S core-and-slot binding
is in the DSP-side image and is **unknown** here.

## The data model that ties it together

The sounds themselves are in the **plaintext init-parameter container** (no key, a simple
compression, CRC-checksummed and rebuildable): a system section, patterns, kits, tones, and PCM
records. A kit record holds, per instrument, a **tone id** (the join key that selects the voice or
DSP program) and the parameter fields above. The tone id resolves to a PCM record (wave pointers) for
sample voices or to a named DSP program for synth voices. Because this container is plaintext and
rebuildable, the *data* side — which sound plays, with which samples and parameters — is fully open;
it is the *program* side (the DSP microcode) that is gated behind the undelivered DSP-side image.

## Running a program of one's own

Three levers, of which only the last needs no new firmware-delivery mechanism:

- **Swap a program source block, or patch the loader.** Both live in the DSP-side image, which is not
  part of any update file we can rebuild. Blocked on a DSP-side delivery path we do not have.
- **Write a program into a DSP aperture at runtime.** The DSP program apertures and the
  `0x41100000` control block are memory-mapped from the ARM side, so a CORE0 agent that can write
  memory and call a function — exactly what our documented [live monitor](sysex-live-roundtrip.md)
  does — can place a program image into a DSP program aperture and trigger the enable step, with no
  reflash and no DSP-side update. This is the natural bridge from our host-side
  [DSP toolkit](../../dsp/roadmap.md) (which compiles programs to these very words) to the hardware.
  The risks are real and DSP-local: an over-budget program hangs that core until a power cycle, and
  live-rewriting a running program can wedge it mid-write (so an empty program goes in first, the
  header last). It is a power-cycle risk, not a re-flash risk.

The open questions that gate the first two levers — where the DSP-side image is delivered from, the
descriptor table's real contents, and the driver's setter map — are tracked in
[open questions](../open-questions.md).
