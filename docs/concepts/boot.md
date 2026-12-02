---
title: How the image boots
summary: Start-up scatter-loads code and zero-inits BSS from one descriptor table; there is no hidden firmware above the image's end.
status: draft
sources: [tr8s-team-update/tasks/done/T02-where-ram-banks-come-from.md, tr8s-team-update/docs/image-map.md, tr8s-team-update/docs/rules.md, tr8s/analysis/code_layer.md, tr8s/analysis/boot_hang.md]
parent: Concepts
nav_order: 3
---

# How the image boots

Start-up on the ARM application processor is an ordinary C-runtime bringup driven by a
single table. Nothing exotic happens, and — importantly — **there is no hidden firmware
above the end of the image**. This note states the correct model and corrects an earlier
wrong premise.

## The scatter-load table

Just before the kernel starts, a small bootstrap loop walks a table of `{source,
destination, size, handler}` descriptors. For each entry it dispatches to one of a few
handlers:

- **plain copy** — move a range of bytes verbatim from its stored location to its run-time
  location;
- **zero-fill** — set a range to zero (this is how BSS is initialised);
- **decompress** — expand a compressed byte stream into a wider output (used for the main
  in-SDRAM region, recognisable by its input/output stride mismatch).

From this one table you can read off the entire early layout: what code gets relocated,
what data is copied, and what starts out zeroed.

## What the table does here

- It copies three contiguous ranges from the tail of the image down to tightly-coupled
  memory at `0x01000000` — the kernel/runtime module (see [memory map](memory-map.md)).
- It copies a small initialised-data region to SRAM at `0x20000000` and touches a few
  device/debug register windows.
- It **zero-fills a large SDRAM span** above the image. That span contains the data banks
  (patterns, kits, tones, PCM samples) and the section tables. They come up **empty** and
  are filled later at runtime from stored records — not unpacked from the image.

So the boot sequence is: relocate the fast-memory module → initialise SRAM data → zero all
BSS (including the banks) → hand off to the RTOS, whose per-module initialisers then create
tasks and, as the device runs, load records into the banks.

## Correcting the "hidden firmware above EOF" premise

An earlier working assumption treated the wide stretch of address space above the image's
end as a region of firmware we simply had not read yet — and even as a candidate hiding
place for a boot-time integrity check. That was wrong, and correcting it removed a long
dead end. The evidence:

1. The image file ends exactly at its stated size; there are no bytes at or above that
   offset to read. A range above the end is not "unreadable firmware", it is memory that
   does not exist in the image.
2. The scatter-load table explicitly **zero-fills** the span that contains the data banks
   and section tables. They are BSS, initialised to zero at boot.
3. The banks sit directly inside that zeroed span and are populated at runtime from the
   device's stored data, not from any in-image source.

The practical lesson, captured as a project rule, is: **compute the file offset and check
it against the file length before making any claim about an address.** Likewise, a function
that appears to run "outside the image" is almost always ordinary code that was relocated —
find its copy descriptor before concluding it is unavailable.

## What we observed vs. what we infer

- **Observed.** The scatter-load table and its copy/zero/decompress handlers; the
  relocation to fast memory; the large zero-fill covering the banks; the banks being empty
  at boot.
- **Inferred.** That the address space above the image is working memory rather than
  firmware (from the file ending at its size and the zero-fill covering that span).

## Open unknowns

- Whether the unit performs any *image-level* validation at boot that a modification would
  break is not settled. Static searches found no obvious self-check, but "no evidence of a
  check" is not the same as "no check", and attempts to run modified images have so far not
  booted cleanly. This is exactly why the project's [safety model](safety-model.md) insists
  on emulate-before-flash and a rehearsed revert.
