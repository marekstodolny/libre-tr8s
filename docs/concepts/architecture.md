---
title: Compute architecture
summary: How the TR-8S splits work across an ARM application processor, a small panel controller, and a dedicated sound-synthesis DSP.
status: draft
sources: [tr8s-team-update/HANDOFF.md, tr8s-team-update/docs/image-map.md, tr8s-team-update/tasks/done/T13-sample-playback-path.md, tr8s-team-update/tasks/done/T16-rtos-tasks.md, tr8s/analysis/subcpu.md, tr8s/analysis/subcpu_protocol.md, tr8s/analysis/dsp_programs.md, tr8s/analysis/platform_subtraction.md]
parent: Concepts
nav_order: 1
---

# Compute architecture

The TR-8S is not a single-processor instrument. Work is divided across three
cooperating processors, and understanding that division is the first thing to get
right, because it sets the hard limit on what owner modifications can and cannot
change.

## The three processors

**1. The ARM application processor.** This is the main brain and the part we can
study directly. It runs the firmware image that an official update file installs:
Thumb-2 code for a Cortex-M-class ARMv7-M core, executing from external SDRAM at
`0x60000000`. Everything you normally think of as "the firmware" lives here — the
sequencer, the user interface and page system, parameter handling, file import and
export to the SD card, and MIDI/SysEx. When this project talks about "the image" or
"the firmware we analyse", it means this ARM application.

**2. A small panel/housekeeping controller (a sub-CPU).** A separate microcontroller
of the STM32F1 class handles low-level housekeeping. Its own firmware is carried
*inside* the ARM update payload as a flat blob and is flashed to the sub-CPU over a
serial (UART) link during an update. Its peripheral footprint — external-interrupt
inputs, a timer, one UART back to the ARM, and nothing resembling an audio or
converter block — is consistent with a **panel controller**: it scans buttons and
encoders and reports events to the ARM. (This role is an inference from the
peripheral mix, not a fully traced data path.) Notably, this sub-CPU firmware is
*unchanged* across the releases that added new sound engines, which reinforces that
it is not part of the audio path.

**3. The BMC DSP sound-synthesis co-processor.** The actual per-sample sound making —
fetching PCM, pitch/interpolation, loop handling, gain and mixing — runs on a
dedicated DSP, reached by the ARM through a register/mailbox block at `0x41100000`.
The ARM's job toward audio is to *set up and feed* this DSP: load sample data into
wave memory, program voice descriptors (start/end/loop points, pitch, gain), and
service completion interrupts. The DSP then does the synthesis on its own.

## Who does what

- **ARM application** — sequencing, UI, file formats, MIDI, parameters, and *deciding
  which voice plays with which parameters*. Fully visible in the update image.
- **Sub-CPU** — panel input scanning and housekeeping. Visible as a blob inside the
  update, but peripheral to sound.
- **BMC DSP** — the drum-synthesis engine itself. **Not** present in the ARM update
  image; its voice microcode is uploaded from a separate region (see below) and runs
  off-image.

## Why this matters

Because the synthesis engine runs on the DSP and is not part of the code we can see or
modify through the normal update path, there is a firm ceiling on owner modification:
you can change *everything the ARM controls*, including how and with what parameters a
voice is triggered, but you cannot replace the sound-generation algorithm itself. The
[scope and ceiling](scope-and-ceiling.md) note develops this consequence.

## What we observed vs. what we infer

- **Observed.** The ARM image executes from `0x60000000`; it drives a DSP through
  `0x41100000` and talks to an STM32-class sub-CPU over UART; the DSP-side program
  names appear as a length-prefixed string pool, but nothing in the ARM code
  addresses that pool by pointer, and the associated payload addresses point into a
  flash window *past* the end of the update payload or into a separate address space.
- **Inferred.** The sub-CPU is a panel/UI controller (from its peripheral set and its
  stability across sound-engine releases). The DSP program payloads most likely live
  outside the update file entirely; reading them would require a hardware flash dump,
  not just an update image.

## Open unknowns

- The exact serial framing on the ARM↔DSP mailbox and the DSP voice-descriptor memory
  layout are only partially recovered.
- Whether any DSP program bytes are compressed *inside* the ARM app, versus living
  wholly in an external flash window, is not settled. Current evidence favours
  external storage.
