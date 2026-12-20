---
title: Boot and bring-up
summary: One narrative for how the TR-8S comes up — from the update image on flash, through the reset stub that builds the kernel, kernel initialisation, to the app's event-flag runtime — linking the detailed notes for each stage.
status: draft
sources:
  - synthesis of this repo's committed boot / kernel / runtime notes (addresses only)
parent: Concepts
nav_order: 3
---

# Boot and bring-up

This page threads the pieces documented elsewhere into one sequence: **image on flash → reset stub
builds the kernel → kernel initialises → app entry → runtime.** Each stage links to the detailed
note that carries its evidence. Everything here is our own clean-room reconstruction from the
decrypted v3.00 image; treat a claim's depth as living in the linked note, not here.

> For the practical inverse — replacing the application with a 100%-own bare-metal image that runs
> with no Roland code, and the ladder method that made its bring-up observable — see
> [Writing a bare-metal firmware](../guides/bare-metal-firmware.md).

## Stage 0 — The image that gets flashed

A TR-8S update is a `tar` container (a `.bin` by extension) carrying an encrypted `App1_Main`
payload and a plaintext `init_param` member. Integrity is plain **CRC-32** (a header word over the
decrypted payload, a file trailer word, an `init_param` trailer) — no cryptographic signature is
involved in the parts we can see. The decrypted `App1_Main` is the application image, and it is
addressed at **`0x60000000`**. See [Firmware update container and
encryption](firmware-image-and-encryption.md).

## Stage 1 — The reset stub builds the kernel

Execution begins at the reset vector in the app image at `0x60000000`. The reset stub runs an
**inline list of ~25 DMA transfers** (a hardware copy engine): it copies a vector table and the
kernel code out of the image into the **TCM module at `0x01000000`**, initialises SRAM, zero-fills
BSS, sets the main stack pointer, and branches to the kernel's reset entry. The reset-stub transfer
list is stable in shape across firmware versions (only a few rows shift, by section size).

The compiler's own scatter-load table is present in the image but **linked-and-dead** — its
`__scatterload` loop has no caller; the inline DMA list is what actually builds the TCM module. See
[How the image boots](boot.md) and [TCM module](../analysis/internals/tcm-module.md).

## Stage 2 — The kernel initialises

The µT-Kernel comes up through **distributed subsystem-init** — there is no single master spawner;
each subsystem's init runs from its own module initialiser, C++-constructor style. During this
stage:

- **Interrupts** get their handlers installed *at run time*: ~20 `tk_def_int`-style sites register
  handlers into a vector/handler table that lives in kernel RAM (not the static table in the
  image), all dispatched through one wrapper that derives the IRQ index as `IPSR − 16`. The numbers
  passed are NVIC IRQ numbers. See [Interrupt dispatch](../analysis/internals/interrupt-dispatch.md).
- **The clock** is a boot-relative monotonic tick: the real-time offset is zeroed at boot and the
  only routine that could set a wall-clock is linked-but-unreachable, so every timestamp is
  elapsed-since-boot. See [Kernel time](../analysis/internals/kernel-time.md).
- **Kernel object tables** (the task-control-block array and the per-object-class control blocks)
  are sized and placed in kernel RAM at init.

## Stage 3 — App entry and the runtime

Tasks are created with `tk_cre_tsk` from inside their respective subsystem inits, not from one
place. Priority is the authoritative ordering signal (MidiIn highest, down through
Control / MIDI-out / StepSeq / SeqDisp / Param / Panel to Idle). The app's engine is **event-flag
driven, not a polling super-loop**: a task blocks in a `tk_wai_flg` wait (OR-wait with auto-clear,
wait-forever) and dispatches one handler per returned bit before blocking again. There is **no
dedicated audio task** — audio rendering runs in the DMA interrupt path. See [RTOS
tasks](../analysis/internals/rtos-tasks.md).

## What is deliberately out of frame

- **Where the DSP microcode lives is an open question.** Earlier notes placed the synth engine's
  program entirely in external storage. But the reset path stages a ~1.2 MiB blob from *inside* the
  image into SDRAM at boot (and the TR-6S image carries a near-identical one), while a
  `DSP … VerifyProg` string names a verify path over a separate `0x10000000` region — so part of the
  DSP program may ship in the image after all. Which it is, and how the pieces relate, is unresolved;
  see [open questions](../analysis/open-questions.md).
- The exact **boot call path** from the reset entry to the individual init sites has not been
  traced end to end.
- Several **peripheral MMIO blocks** are located but not yet identified by function.

For the live list of what is settled and what is still open, see [Open
questions](../analysis/open-questions.md).
