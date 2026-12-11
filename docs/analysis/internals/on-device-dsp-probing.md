---
title: On-device DSP probing (method and results)
summary: "How we probe the live DSP on a running unit — read/write its memory over our own USB-MIDI monitor while audio plays — and what that campaign established: the output tap, the program-window refresh, the one writable-and-stable source region, and the limits of what peek/poke can reach."
status: draft
sources:
  - a campaign of peek/poke/call probes on a running 3.0e unit through our USB-MIDI monitor firmware
  - cross-referenced against the v3.00 application image (static analysis) throughout
parent: Internals
grand_parent: Analysis
nav_order: 26
---

# On-device DSP probing (method and results)

This note records **how** we investigate the live DSP — not the microcode it runs (that is
[the instruction set](dsp-instruction-set.md)) but the surrounding machinery: where the program lives
while it runs, where the audio goes, and what memory a host can usefully touch. It is a method page
plus a results ledger, so the conclusions on the neighbouring pages have a visible provenance.

Everything here was done on the owner's own unit, for the owner's own research, and is non-destructive:
every write is paired with a read-back and a restore, and any mistake is recoverable with a power
cycle. Nothing here is a flashing step.

## The instrument

The probe tool is our own small **USB-MIDI monitor** running on the unit — the same custom-firmware
peek/poke/call channel described in [SysEx live round-trip](sysex-live-roundtrip.md). It lets a host
read a range of the device's memory, write a range, and (for RAM-resident code) call a routine — all
over ordinary MIDI, with the device otherwise running normally. For DSP work the useful targets are the
DSP cluster's apertures and the SDRAM that feeds them.

Two practical notes that shaped the campaign:

- **A sequenced pattern floods the MIDI port** (clock and note traffic), which stalls the peek/poke
  channel. A single sustained voice — e.g. a held tone — gives a steady signal to read *without* that
  flood, so most "while it plays" probing uses a constant tone, not a running pattern.
- **Reads and writes are slow** (kilobytes over MIDI), so the campaign works from small, targeted
  windows chosen from the static map, not broad dumps.

## What the campaign established

### The program window refreshes itself

The DSP runs each engine's program out of a **program-RAM window**. We can read the live program there,
and uploading a program into it does run (that is how the [instruction set](dsp-instruction-set.md) is
measured — upload a known program, run one tick, read the result window). But a *partial* edit to the
window does **not** stick: within about a second the device's own loader has copied the program back
over it. Observed directly — zeroing part of the window and reading back a moment later shows the
engine has already restored much of it. This is the copy-and-verify loader behaving as
[DSP program runtime](dsp-runtime.md) describes, now confirmed as a continuous, every-tick refresh
rather than a one-time boot load.

The consequence: **you cannot persistently change a running program by poking its window** — the
refresh wins. Whole-window replacement "works" only in the sense that it overruns the engine and
produces noise, not a clean voice; it is replacing the engine with a stub, not adding a voice.

### One region is writable *and* stable

The loader copies each program/coefficient block **from a source in SDRAM** into the aperture. Those
source bytes are *read* by the loader, never written by it — so a host write there is not overwritten
by the refresh. We confirmed this directly: a sentinel written into a source-side word survived several
refresh cycles, where the same write into the aperture would have been erased within a second. This is
the one place on-device writes are both accepted and persistent. (Its usefulness for *changing sound*
is still bounded by everything in the output-path note below.)

### The audio output is not a buffer

A natural goal is to change the sound by writing the output. We tested where the output lives and found
it is **not a memory buffer at all** — it is a hardware serial stream; the memory windows that read as
the live signal are read-only monitors. This is important enough to have its own page:
[DSP audio output path](dsp-audio-output.md). The campaign's role was to supply the on-device half of
that result: with a steady tone playing, the live-signal window reads the tone and *varies*, while
writes to it have no effect and writes to the stored output cells are inaudible.

### Stock voice parameters are upstream of the DSP

Turning a front-panel voice control (for instance a drum's tune) while watching DSP memory perturbs a
*broad* region of the voice's compute window rather than flipping one coefficient — because the compute
window is live, tick-by-tick state, and the actual parameter is held in a CPU-side control structure
and pushed to the DSP each tick (see [DSP program runtime](dsp-runtime.md)). So there is no single
"tune word" in DSP memory to patch; the parameter lives on the CPU side.

## What on-device probing can and cannot do

Pulling the results together:

- **Can:** read the live mixer monitor (observe the actual audio numerically); upload a known program
  and read its computed results (the measurement method behind the instruction set and the delay
  studies); write-and-persist into the SDRAM source region; read/characterise any aperture while audio
  plays.
- **Cannot:** change the running sound by writing memory — the output is hardware serial (no buffer),
  the program window self-refreshes, and stock parameters are CPU-side. Making the device play a voice
  *we* designed means delivering a changed program through the device's own loader — a firmware-delivery
  problem that is deliberately out of scope for this project.

This boundary is the honest ceiling of the current toolset, and it is why the
[voice framework](../../concepts/dsp-voice-framework.md) targets the host (emit and simulate microcode)
rather than the device.
