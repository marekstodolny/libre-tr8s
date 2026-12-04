---
title: RTOS and tasks
summary: The firmware runs on µT-Kernel 2.00.01; a summary of its tasks, their priorities, and where audio, UI and sequencer work run.
status: draft
sources: [tr8s-team-update/tasks/done/T16-rtos-tasks.md, tr8s-team-update/tasks/done/T07-map-the-tcm-module.md, tr8s-team-update/tasks/done/T13-sample-playback-path.md]
parent: Concepts
nav_order: 5
---

# RTOS and tasks

The ARM application is a multitasking program running on a real-time operating system:
**µT-Kernel 2.00.01** (the version string is present in the relocated kernel module). The
kernel's performance-critical port code — the critical-section primitives, the context
switch/yield, and a small library of memory and C++ runtime helpers — lives in the fast
tightly-coupled memory module at `0x01000000` described in the [memory map](memory-map.md).
The application tasks themselves run from SDRAM.

## How tasks are created

Each subsystem creates its own task(s) during its own initialisation, through the kernel's
task-creation service. There is **no single master spawner**; start-up is distributed
across the module initialisers, consistent with C++-style per-module construction. In
µT-Kernel's convention a *lower* priority number means *higher* urgency (priority 1 is the
most urgent).

## The task set (by urgency)

Roughly two dozen application tasks were recovered. The table below is a summary — names
come from the firmware's own 8-byte task labels where present, and the "services" column is
a one-line purpose.

| task | priority | services |
|---|---|---|
| MIDI input | 2 | MIDI/clock input — the most timing-critical work |
| Preview / audition | 5 | triggers preview sounds |
| Control | 5 | main control / sound-engine driver tick |
| MIDI out (DIN) | 6 | MIDI output on the DIN port |
| MIDI out (USB) | 6 | USB-MIDI output |
| Step sequencer | 8 | the step clock / sequencer engine |
| Sequencer display | 9 | sequencer LED and display refresh |
| Parameter | 10 | parameter processing |
| Panel | 18 | panel UI / page system (largest stack) |
| SysEx send | 19 | bulk/parameter SysEx output |
| MIDI watchdog | 20 | active-sensing / timeout handling |
| QSPI writer | 22 | delayed flash programming |
| Process queue | 23 | background command-queue worker |
| USB mass-storage | 23 | thumb-drive class handling |
| SD detect | 23 | SD-card insert/remove detection |
| Parameter storage | 24 | saving parameters to storage |
| Child / background | 25 | generic background worker |
| Idle | 26 | the idle task |

Several additional generic worker threads are created through a common C++ wrapper without
self-describing names; their priorities and stacks are known but their precise purposes are
not all identified.

## Where the real work runs

- **Audio.** There is **no dedicated audio-render task** in the task set. This is the key
  structural fact: real-time sound generation is *not* task-scheduled on the ARM. It is
  handled in the audio DMA/interrupt path and, above all, offloaded to the BMC DSP
  co-processor (see [architecture](architecture.md)). At task level, the sound-adjacent
  work is the **Control** task (driving the engine each control tick) and the
  **Preview** task (auditioning kits/samples) — both at the highest non-MIDI priority.
- **UI.** The **Panel** task is the UI/page state machine (it carries the largest stack),
  with the **Sequencer display** task refreshing LEDs and the display.
- **Sequencer.** The **Step sequencer** task is the step-clock engine that advances the
  pattern.

## What we observed vs. what we infer

- **Observed.** The kernel identity and version; the task-creation service and its packet
  layout; the recovered entries, priorities and stack sizes; the absence of an audio task.
- **Inferred.** The one-line purpose of each task (from its label and the code it reaches);
  the distributed, per-module start-up ordering.

## Open unknowns

- The exact global call sequence at boot (which module initialises first) was not traced;
  priority is the reliable guide to runtime ordering, not creation order.
- A few generic worker threads and one lazily-created worker have known scheduling
  parameters but unidentified roles.

## Licensing note

The RTOS is **µT-Kernel 2.00.01**, used under **T-License 2.0** from the T-Engine Forum
(tron.org), per the open-source notice in the unit's owner's manual; the manual also credits
eSOL's **eParts** platform. This is relevant to the project: µT-Kernel source under T-License 2.0
is an openly available component — see the publishing policy's note on OSS.
