---
title: Scope and ceiling
summary: An honest account of what owner modification can reach on the TR-8S (the ARM application) and what it cannot (the DSP synthesis engine).
status: draft
sources: [tr8s-team-update/HANDOFF.md, tr8s-team-update/tasks/done/T13-sample-playback-path.md, tr8s-team-update/tasks/done/T12-parameter-consumption.md, tr8s-team-update/tasks/done/T16-rtos-tasks.md, tr8s/analysis/subcpu.md, tr8s/analysis/dsp_programs.md]
parent: Concepts
nav_order: 6
---

# Scope and ceiling

This note sets expectations honestly. The TR-8S is a very open target in one half and a
closed one in the other, and knowing exactly where the wall is saves a lot of wasted
effort. The short version: **owner modification reaches everything the ARM controls directly.
The DSP's sound-synthesis engine cannot be changed by editing the update image — but the DSP is
a *programmable* processor, not fixed-function silicon, so reaching it is a deeper, hardware-measured
project rather than a closed door.**

## What is in reach (the ARM application)

The firmware that an official update installs is the ARM application, and it is fully
visible to static analysis. That means owner modifications can, in principle, reach
everything that firmware is responsible for:

- the **step sequencer** and its timing;
- the **user interface** — pages, menus, panel behaviour, display;
- **MIDI and SysEx** — input, output, clock, bulk/parameter messages;
- **file I/O** — reading and writing the device's own data files on the SD card;
- **parameter handling** — how parameters are stored, displayed and consumed;
- crucially, **how and with what parameters a voice is triggered** — which sample a note
  plays, its start/end/loop points, pitch and gain, and when it fires.

That last point is worth emphasising: the trigger decision and the voice parameters are the
ARM's job. So a modification can change *what the DSP is told to play and how*, which is a
large and genuinely useful playground.

## What is out of reach by editing the update image (the DSP synthesis engine)

The actual per-sample synthesis — fetching PCM from wave memory, pitch/interpolation, loop
wrap, gain and the final mix — runs on the **BMC DSP co-processor**, reached by the ARM
through a mailbox at `0x41100000`. The ARM only hands the DSP its voice parameters and then
services completion interrupts; it does not run the sample loop itself. The analysis of the
playback path confirms this directly: there is no ARM-side per-sample fetch loop comparing a
cursor against the loop/end points, and no ARM-side per-sample gain multiply in the playback
path.

The microcode source is now settled: the DSP's operational program **ships inside the update
image**, as a marker-framed program bank within the ARM-side DSP-driver module that boot-stages
to SDRAM (the external flash region holds wave/sample data, not DSP code). But that does **not**
make it editable from the image, for a specific reason:

1. The firmware copies the microcode into DSP program RAM but never executes or decodes it (the
   loader is an aligned host→DSP byte copy with a read-back verify). So the **per-opcode
   *semantics* — what each instruction computes — are not in the update image**; they live only in
   the DSP core's own decoder, and recovering them needs measuring the DSP on hardware. The
   instruction *structure* (where one instruction ends and the next begins) is a separate question:
   the microcode bytes themselves are in the image, so the structure may be statically recoverable
   (early work suggests so, not yet confirmed) — but structure without semantics is not enough to
   rewrite a voice.
2. You therefore **cannot replace the drum-synthesis algorithm by modifying the update image** —
   you can change how it is driven, not what it fundamentally is.

But "out of reach of image-editing" is **not** the same as "impossible". The DSP is a programmable
core with loadable program RAM, and no cryptographic signature guards a DSP program (the load check
is a plain read-back compare; the only encryption is the outer update container, which is a separate,
already-understood matter). The sibling Roland **SYSTEM-1/SYSTEM-8** project — on the same BMC DSP
silicon — recovered that DSP's instruction set by **measuring it on hardware** (loading known
microcode, reading result registers) and now builds and runs *custom* synth engines on it. The same
route is open here in principle: recover the TR-8S DSP ISA by hardware measurement (a DSP program-RAM
read/write probe on a running unit), then build the microcode, rather than editing the image. That is
a substantially deeper, hardware-in-the-loop undertaking than ARM-side modification — but it is a
frontier, not a wall.

## A note on the third processor

There is also a small panel/housekeeping sub-CPU (an STM32-class microcontroller). Its
firmware *is* carried in the update and could in principle be modified, but it handles panel
input and housekeeping, not sound, and it has stayed unchanged across sound-engine releases.
It does not move the ceiling.

## The honest summary

> Large, useful playground; a hard wall to *image-editing*, but a reachable (deep) frontier
> beyond it. Features that modify the update should live inside the ARM's authority — the
> sequencer, UI, MIDI, files, parameters, and the triggering of voices — and not try to
> reimplement the synthesis from the image. Reaching the synthesis itself is a separate,
> hardware-measured project (recover the DSP ISA on a running unit, then load custom microcode),
> demonstrated on the same silicon family but not yet done here.

## What we observed vs. what we infer

- **Observed.** The ARM drives the DSP through `0x41100000` and passes it voice parameters;
  no ARM-side sample loop or per-sample gain exists in the playback path; parameter code on
  the ARM reads INST/KIT parameters for storage and display rather than applying them
  per-sample.
- **Observed (since confirmed).** The DSP's operational program ships **in-image** as a
  marker-framed program bank inside the staged DSP-driver module; the ARM copies it to the DSP
  as an opaque sized blob and read-back-verifies it, never decoding it — so the instruction set
  is absent from the image. Cross-checked against the TR-6S image (same DSP apertures and sizes)
  and the SYSTEM-1/8 toolchain (shared container/markers, diverged instruction encoding).
- **Inferred.** That the sub-CPU is a panel controller and not sound-relevant.

## Open unknowns

- The exact DSP voice-descriptor layout and the full mailbox register map are only
  partially recovered.
- **The DSP instruction set itself.** It is not in the firmware and can only be recovered by
  measuring the DSP on a running unit (write known microcode, read result registers) — the method
  the SYSTEM-1/8 project used on the same silicon. The enabling tool is a DSP program-RAM
  read/write probe; building it (and then deriving the ISA) is the current frontier for reaching
  the synthesis engine.
