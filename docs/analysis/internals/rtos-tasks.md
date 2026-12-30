---
title: RTOS tasks — the µT-Kernel task list and where audio/UI/sequencer run
summary: The application's µT-Kernel tasks (names, entries, priorities, purpose), where UI and sequencer work run, and the finding that there is no dedicated audio task — rendering is in the DMA IRQ path / on the DSP.
status: draft
sources:
  - tr8s-team-update/tasks/done/T16-rtos-tasks.md
  - tr8s-team-update/tasks/done/T11-page-system.md
  - tr8s-team-update/tasks/blocked/T10-step-clock.md
  - tr8s-team-update/tasks/done/T13-sample-playback-path.md
parent: Internals
grand_parent: Analysis
nav_order: 8
---

# RTOS tasks: what the µT-Kernel runs

This note lists the µT-Kernel tasks the application creates and says where the audio, UI, and
sequencer work actually run. Addresses (v3.00 ARM image, base `0x60000000`) are evidence only;
the task entry points, priorities, and stack sizes below are our own recovered data, not
reproduced manufacturer code.

The RTOS is µT-Kernel 2.00.01 (identified by a version string in the second-module extract).
Task creation goes through the kernel's `tk_cre_tsk` service, reached via a veneer into the
second module. The create packet carries an entry point, a priority, a stack size, and (when
the "named task" attribute is set) an 8-byte task name. In µT-Kernel convention **priority 1 is
highest; larger numbers are lower.** [observed, T16]

## The task list

Twenty-two direct `tk_cre_tsk` call sites were recovered by a byte-level call sweep; the named
tasks, sorted by priority (highest first): [observed, T16]

| name | priority | stack | purpose |
|---|---|---|---|
| MidiIn | 2 | 0x1000 | MIDI / clock input receive — most timing-critical |
| PrevSd | 5 | 0x800 | preview / audition sound trigger |
| Control | 5 | 0x800 | main control / sound-engine driver tick |
| MidiOut | 6 | 0x1000 | MIDI DIN output |
| MidiOutUsb | 6 | 0x1000 | USB-MIDI output |
| StepSeq | 8 | 0x1000 | step sequencer / step clock |
| SeqDisp | 9 | 0x1000 | sequencer LED / display refresh |
| Param | 10 | 0x2800 | parameter processing / consumption |
| Panel | 18 | 0x4000 | panel UI / page system (largest stack) |
| SendDT1 | 19 | 0x400 | SysEx DT1 bulk / parameter send |
| MidWDog | 20 | 0x400 | MIDI watchdog / active-sensing timeout |
| QSPIDlyP | 22 | 0x400 | QSPI flash delayed-program writer |
| ProcQ | 23 | 0x1000 | processing / command-queue worker; probably never created (see below) |
| UhMscWrp | 23 | 0x800 | mounts and unmounts the SD card when SDdet reports a change, despite its USB-host name |
| SDdet | 23 | 0x400 | SD-card insert / remove detect |
| PrmStrg | 24 | 0x2000 | parameter storage (save to flash / SD) |
| Child | 25 | 0x1000 | generic child / background worker |
| Idle | 26 | 0x200 | idle task |
| Vpx | 28 | 0xC00 | uncertain (voice / metering?) — name not self-explaining |

**ProcQ** has a create routine (`0x60001B4A`), but no direct call or stored pointer to it was found
in the image, so it probably never runs. A computed address could escape that search. [inferred]

Beyond these there are: one **lazy on-demand worker** (priority 31, created only when its id
slot is empty); and **five unnamed C++ "Thread" workers** created through a generic wrapper
(priorities 26–29, no names because the create attribute omits the name). The total is about 26
application tasks. [observed, T16]

### The unnamed workers run USB storage mode

All six are created on one path: the switch to USB storage mode (`0x60047FF8`), which unmounts the SD
card and then starts the USB mass-storage device (`0x60046E62`). No other way to create them was found,
so they probably don't exist in normal use. [observed; the last part is inferred]

| Entry | Priority | Created at | Purpose |
|---|---:|---|---|
| `0x60075026` | 26 | `0x6007526C` | USB device stack: finishes completed transfers [inferred] |
| `0x600775B8` | 27 | `0x6007526C` | USB device stack: dispatches controller events [inferred] |
| `0x6005904C` | 28 | `0x60058EE0` | mass storage: handles reset and endpoint events [inferred] |
| `0x600692E4` | 28 | `0x6006934E` | USB device stack: handles queued requests, including start and stop [inferred] |
| `0x6006A78C` | 29 | `0x60058EE0` | mass storage: receives commands and answers with the standard `USBS` status block [observed] |
| `0x6005A4E0` | 31 | `0x6005A55A` | the lazy worker: runs the connect and disconnect callbacks [inferred] |

## Where audio runs — no dedicated audio task

There is **no** "Audio" or "render" task among them. Real-time voice rendering is therefore not
task-scheduled: it runs in the audio DMA/interrupt path (hard real-time) and, for per-sample
synthesis, on the BMC DSP co-processor (see the sample-playback note). [observed/inferred, T16]
The task-level sound work is **Control** and **PrevSd** (both priority 5, the highest after
MidiIn): Control drives the engine each control tick, PrevSd handles kit/sample auditioning.
[observed, T16] The specific audio-IRQ/codec handler was not located within this task-focused
pass, so the "rendering is in the DMA IRQ path" half is marked inferred. [inferred, T16]

## Where the UI runs

The UI runs in **Panel** (priority 18, a 16 KB stack — the page-system state machine) with
**SeqDisp** (priority 9) refreshing the sequencer LEDs/display. The page system Panel drives is
a flat registry of page descriptors with a message-ring event pump dispatching encoder/button
events to the current page. [observed, T16/T11]

## Where the sequencer runs

The sequencer timebase runs in **StepSeq** (priority 8) as the control/bridge layer, with the
real-time pulse distribution one level down in the second (TCM) module (see the step-clock note).
[observed, T16/T10]

StepSeq's body is an **event-flag wait-dispatch loop**, not a polling super-loop. Each pass blocks
in a µT-Kernel `tk_wai_flg` wait — OR-wait with auto-clear, wait-forever timeout — on its task's
event-flag id, then tests the returned bit pattern and calls one handler per set bit before
blocking again. The task sleeps inside the wait until the kernel wakes it; it never free-runs
re-reading state. This is the app's general engine shape: work is driven by event flags the kernel
sets, and the wait primitive is reached through a `movw/movt` veneer into the kernel module — which
is also why direct-call scans of the app image alone under-count how tasks are wired. [observed,
T59; blind-reconfirmed]

## Start-up ordering

There is **no single master spawner.** Each `tk_cre_tsk` lives inside its own subsystem-init
function, called during boot from the respective module initialisers — a distributed,
C++-module/constructor-style start-up. The kernel-adjacent inits (Child, Idle) come up first; the
exact global call sequence requires tracing boot/usermain and was out of scope. Priority is the
authoritative runtime-ordering signal: MidiIn (2) > Control/PrevSd (5) > MIDI-out (6) >
StepSeq (8) > SeqDisp (9) > Param (10) > Panel (18) > … > Idle (26). [observed, T16]

## Known / inferred / unknown

- **Known (observed):** `tk_cre_tsk` and the create-packet layout; the named task list with
  entries, priorities, stacks, and purpose; that there is no dedicated audio task; where UI and
  sequencer run; distributed start-up; that StepSeq (and the app engine generally) is
  event-flag-driven — blocks on `tk_wai_flg` and dispatches on the returned bits — not a polling
  super-loop.
- **Inferred:** audio rendering runs in the DMA IRQ path (the specific handler was not located);
  Vpx's purpose; that ProcQ is never created; most of the storage-mode workers' individual roles.
- **Unknown:** the exact global boot call sequence.
