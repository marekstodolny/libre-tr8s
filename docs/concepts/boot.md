---
title: How the image boots
summary: Start-up copies code and zero-inits BSS at power-on via the reset stub's own boot-copy list, hands off to a micro T-Kernel RTOS that brings up its object modules and one initial task, and that task calls the application entry point; a linked compiler scatter table is present but never executed, and there is no hidden firmware above the image's end.
status: draft
sources: [tr8s-team-update/tasks/done/T02-where-ram-banks-come-from.md, tr8s-team-update/docs/image-map.md, tr8s-team-update/docs/rules.md, tr8s/analysis/code_layer.md, tr8s/analysis/boot_hang.md, our v3.00 boot-chain reconstruction]
parent: Concepts
nav_order: 4
---

# How the image boots

Start-up on the ARM application processor is an ordinary C-runtime bringup, driven by the
reset stub's own inline boot-copy list. Nothing exotic happens, and — importantly — **there
is no hidden firmware above the end of the image**. This note states the correct model and
corrects two earlier wrong premises: the hidden-firmware assumption, and an attribution of
the boot copy to the compiler's scatter table (which is linked in but never runs).

## The boot copy

At power-on the reset stub runs its own inline list of memory transfers — it is **not**
driven by the compiler's scatter table. Each entry is a destination, a length and (for a
copy) a source, handed to a small hardware copy engine. Two kinds of transfer appear:

- **plain copy** — move a range of bytes verbatim from its stored location in the image to
  its run-time location;
- **zero-fill** — set a range to zero (this is how BSS is initialised).

From this list you can read off the entire early layout: what code gets relocated, what data
is copied, and what starts out zeroed.

A standard compiler scatter-load table (`{source, destination, size, handler}` records, with
copy and zero-fill handlers) is **also** linked into the image, but the loop that would walk
it has no caller, so it never executes — the stub's hand-written list overrides it. The
table's records describe almost the same layout, which makes it a useful cross-check on the
map, but it is not the live path. (Both facts were re-derived from our image by two
independent disassemblers; a run-time-computed jump into the dead loop cannot be ruled out by
static analysis alone.)

## What the boot copy does here

- It copies the fast-memory module from the tail of the image down to tightly-coupled
  memory at `0x01000000` — the kernel/runtime module (see [memory map](memory-map.md)).
- It copies a small initialised-data region to SRAM at `0x20000000`.
- It **zero-fills a large SDRAM span** above the image. That span contains the data banks
  (patterns, kits, tones, PCM samples) and the section tables. They come up **empty** and
  are filled later at runtime from stored records — not unpacked from the image.

So the boot sequence is: relocate the fast-memory module → initialise SRAM data → zero all
BSS (including the banks) → hand off to the RTOS, whose per-module initialisers then create
tasks and, as the device runs, load records into the banks.

## From reset to the application

Once the boot copy has placed the runtime module in fast memory, control passes to a
**micro T-Kernel RTOS** — the kernel identifies itself with a start-up banner naming
version 2.00.01. The kernel brings itself up in a fixed order:

1. **Port bring-up** — it installs its own exception and interrupt vectors and the
   dispatch/trap plumbing (see [interrupt dispatch](../analysis/internals/interrupt-dispatch.md)),
   then switches the processor to the kernel's vector table in fast memory.
2. **Object modules** — it walks a kernel name table and runs each module's initialiser in
   turn: tasks, semaphores, event flags, mailboxes, mutexes, rendezvous ports, message
   buffers, fixed- and variable-size memory pools, cyclic and alarm handlers, and the
   subsystem table. Each initialiser carves a fixed pool of control blocks out of the
   kernel's workspace, so the counts and block sizes are baked into the image
   (see [RTOS](rtos.md) and [RTOS tasks](../analysis/internals/rtos-tasks.md)).
3. **Initial task** — it creates and starts one initial task. That task prints the kernel
   banner and calls the application entry point.

The application entry point is a thin stub (**`usermain`**) that jumps, through a small
veneer table in fast memory, back into the application proper in SDRAM near the image base.
From there Roland's application runs as ordinary T-Kernel tasks on the documented 2.00
API — which is what makes the kernel side of the image legible: its calls are a published
interface, not bespoke code.

## The second core

Start-up also brings up a **second processor core**. Dedicated start-up code copies a
separate code image into the second core's tightly-coupled memory and a larger program into
high SDRAM, releases the core from reset, and waits for it to answer over a shared-memory
handshake before continuing; the same path exposes a debug console the second core prints to.
The audio/DSP work runs there (see [DSP runtime](../analysis/internals/dsp-runtime.md)); the
application core and the second core rendezvous through shared memory, not a bus the image
maps directly.

## Where custom code would attach

Read as a contract, a bootable image must present the reset stub and its boot-copy list,
let the kernel bring up its modules, and reach `usermain`. The clean extension point for
*added* behaviour is that application entry: a new task registered there — created with the
same documented `tk_cre_tsk` call the stock code uses — runs alongside the stock application
rather than replacing it. The project's [safety model](safety-model.md) (emulate before
flash, rehearsed revert) governs any such change; nothing here is flashed without that.

## Correcting the "hidden firmware above EOF" premise

An earlier working assumption treated the wide stretch of address space above the image's
end as a region of firmware we simply had not read yet — and even as a candidate hiding
place for a boot-time integrity check. That was wrong, and correcting it removed a long
dead end. The evidence:

1. The image file ends exactly at its stated size; there are no bytes at or above that
   offset to read. A range above the end is not "unreadable firmware", it is memory that
   does not exist in the image.
2. The boot copy explicitly **zero-fills** the span that contains the data banks
   and section tables. They are BSS, initialised to zero at boot.
3. The banks sit directly inside that zeroed span and are populated at runtime from the
   device's stored data, not from any in-image source.

The practical lesson, captured as a project rule, is: **compute the file offset and check
it against the file length before making any claim about an address.** Likewise, a function
that appears to run "outside the image" is almost always ordinary code that was relocated —
find its copy descriptor before concluding it is unavailable.

## What we observed vs. what we infer

- **Observed.** The reset stub's inline boot-copy list and its copy and zero-fill handlers
  (and the linked but unexecuted compiler scatter table); the relocation to fast memory; the
  large zero-fill covering the banks; the banks being empty at boot.
- **Inferred.** That the address space above the image is working memory rather than
  firmware (from the file ending at its size and the zero-fill covering that span).

## Open unknowns

- Whether the unit performs any *image-level* validation at boot that a modification would
  break is not settled. Static searches found no obvious self-check, but "no evidence of a
  check" is not the same as "no check", and attempts to run modified images have so far not
  booted cleanly. This is exactly why the project's [safety model](safety-model.md) insists
  on emulate-before-flash and a rehearsed revert.
