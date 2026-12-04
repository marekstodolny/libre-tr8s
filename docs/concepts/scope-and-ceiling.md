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
effort. The short version: **owner modification can reach everything the ARM controls; it
cannot reach the DSP's sound-synthesis engine.**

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

## What is out of reach (the DSP synthesis engine)

The actual per-sample synthesis — fetching PCM from wave memory, pitch/interpolation, loop
wrap, gain and the final mix — runs on the **BMC DSP co-processor**, reached by the ARM
through a mailbox at `0x41100000`. The ARM only hands the DSP its voice parameters and then
services completion interrupts; it does not run the sample loop itself. The analysis of the
playback path confirms this directly: there is no ARM-side per-sample fetch loop comparing a
cursor against the loop/end points, and no ARM-side per-sample gain multiply in the playback
path.

Two consequences follow:

1. The DSP's voice microcode is **not something you can read or alter out of the ARM
   update image**. Part of the picture has since sharpened: an ARM-side DSP-*driver*
   module, staged to SDRAM at boot, does carry DSP program **data payloads** inside the
   update image (a separate external region holds other bytes), so some DSP program data
   ships in the file after all. But those payloads are opaque to the ARM tooling — data,
   not ARM code — and replacing them is a different and much harder proposition than
   editing the ARM firmware. Settling which bytes the DSP actually *runs* still needs a
   live hardware read.
2. You therefore **cannot replace the drum-synthesis algorithm** by modifying the update
   image. You can change how it is driven, not what it fundamentally is.

## A note on the third processor

There is also a small panel/housekeeping sub-CPU (an STM32-class microcontroller). Its
firmware *is* carried in the update and could in principle be modified, but it handles panel
input and housekeeping, not sound, and it has stayed unchanged across sound-engine releases.
It does not move the ceiling.

## The honest summary

> Large, useful playground; one hard wall. Features are designed to live inside the ARM's
> authority — the sequencer, UI, MIDI, files, parameters, and the triggering of voices —
> and not to try to reimplement the synthesis the DSP performs.

## What we observed vs. what we infer

- **Observed.** The ARM drives the DSP through `0x41100000` and passes it voice parameters;
  no ARM-side sample loop or per-sample gain exists in the playback path; parameter code on
  the ARM reads INST/KIT parameters for storage and display rather than applying them
  per-sample.
- **Inferred.** That the DSP program is split — some program **data payloads** ride inside
  the update file (carried by the ARM DSP-driver module staged at boot) while a separate
  external region holds other bytes; that the sub-CPU is a panel controller and not
  sound-relevant.

## Open unknowns

- The exact DSP voice-descriptor layout and the full mailbox register map are only
  partially recovered.
- Which bytes are the DSP's *operational* program is still open: an ARM-side DSP-driver
  module in the update carries program data payloads, and a separate external region holds
  different bytes. A live hardware read would settle which the DSP actually runs.
