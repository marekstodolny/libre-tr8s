---
title: Memory map overview
summary: A conceptual tour of the address regions the ARM firmware uses — the SDRAM image, the TCM module, BSS and the data banks.
status: draft
sources: [tr8s-team-update/docs/image-map.md, tr8s-team-update/docs/rules.md, tr8s-team-update/tasks/done/T02-where-ram-banks-come-from.md, tr8s-team-update/tasks/done/T07-map-the-tcm-module.md, tr8s/analysis/tcm-image-map.md, tr8s/analysis/code_layer.md]
parent: Concepts
nav_order: 2
---

# Memory map overview

This is a conceptual map of where the ARM firmware's code and data live in the address
space. It is deliberately a *shape*, not a byte-level dump: the goal is to let a reader
reason about what is in the image, what is runtime RAM, and why that distinction keeps
tripping people up.

## The golden rule: check file bounds first

The ARM image is loaded at base `0x60000000` and is a fixed size (about 2.5 MB; the v3.00
image is `0x26AFC0` bytes). For any address you care about, the file offset is simply
`address − 0x60000000`, and if that offset is past the end of the file, **the address is
not in the image at all** — it is memory that only exists at runtime. A great deal of
early confusion came from treating runtime RAM above the image as if it were "hidden
firmware". It is not; it is ordinary RAM that starts out zeroed.

## The regions

**Application image — external SDRAM at `0x60000000`.** The code and read-only data the
update installs. Thumb-2, ARMv7-M. This is the whole of "the firmware we analyse".

**The TCM module — relocated code at `0x01000000`.** At start-up, the C-runtime copies
three contiguous ranges from near the end of the SDRAM image down into tightly-coupled
memory at `0x01000000` (about 70 KB). This is not a separate binary: it is ordinary code
that happens to be *stored* in the image at one address and *runs* at another, placed in
fast memory for speed. It holds the RTOS kernel port and a small C++ runtime / stream
object layer (see [the RTOS note](rtos.md)). A recurring mistake is to call a function
"unavailable" because it runs at `0x0100xxxx`; the fix is always to find the copy
descriptor and realise the bytes are in the file after all. For the v3.00 image that copy
begins at image `0x6025962C` — its first word is the module's initial stack pointer
(`0x01050800`) and the SysTick vector at `+0x3C` is `0x010054AD`, a valid ARMv7-M vector
table — so a runtime address `R` in the module is the image address
`0x6025962C + (R − 0x01000000)` (for example runtime `0x010087DC` is image `0x60261E08`,
which disassembles as ordinary Thumb code). Only about 70 KB past `0x6025962C` is
image-backed: `0x01050800` is a RAM stack top, not a module size, so addresses above
roughly `0x01011994` map past the end of the file and are live RAM, not bytes you can read
from the image.

**SRAM `.data`/`.bss` at `0x20000000`.** A small initialised-data region and its
zero-filled companion, set up by the same start-up copy/zero table.

**BSS and the data banks — zeroed SDRAM above the image.** Everything above the image's
end sits in a large SDRAM span that start-up simply *zero-fills*. The important data
banks live here and therefore **come up empty**, to be populated at runtime:

| bank | role |
|---|---|
| PTN | pattern records |
| KIT | kit records |
| TONE | tone records |
| PCMT | tone-sample (PCM) records |

These banks are **not** unpacked from the image. They are filled later by the load path,
which reads records from the device's own storage (the `A:/ROLAND/TR-8S/BACKUP` area and
related paths), not from a compressed blob inside the update. A **section table** and a
small **section-pointer table** — both also in the zeroed span — describe each bank's
location and size so the rest of the firmware can find them.

**External NOR flash — behind a controller at `0x41100000`, *not* flat-mapped.** A large
NOR device holds the PCM sample/wave store (the bytes the PCMT bank records ultimately point
at) together with a few small index tables. It is reached through a controller in the
peripheral window, not as ordinary memory: a plain CPU load from the nominal `0x10000000`
window does not return flash contents, and the firmware instead drives the controller a
16-bit word at a time (set an address, trigger, poll a busy flag, read the data word). The
device is about **64 MiB** of 16-bit words; the controller ignores address bits above the
chip size, so the space mirrors every 64 MiB. This is the "flash window beyond the update
payload" that earlier notes left open — it is sample/wave data and tables, **not** code, and
none of it is carried inside the update image.

**Peripheral and debug windows.** Start-up also touches a few device windows directly: a
small block of debug/trace registers, the system control space, and the hardware blocks
used for audio (a DSP mailbox and the codec clock generators). These are device
registers, not image content. The on-chip peripheral blocks in the `0x40000000` window —
and which of them are chip-common across the BMC-family SoC rather than specific to the
TR-8S — are catalogued in the [peripheral-blocks note](../analysis/internals/peripheral-blocks.md).

## How start-up assembles this

A single table drives the whole layout: each entry is a `{source, destination, size,
handler}` descriptor, and the handler is either a plain copy, a zero-fill, or a
decompressor. Reading that table is the fastest way to answer "where did this code or
data come from" and "what starts out zeroed". The [boot note](boot.md) walks the process.

## What we observed vs. what we infer

- **Observed.** The image base and size; the relocation of the TCM module to
  `0x01000000`; the large zero-fill that covers the data banks and section tables; the
  banks being empty at boot and filled from stored records at runtime.
- **Inferred.** That the wide stretch of address space above the image is runtime
  working memory (BSS), not firmware — supported by the image ending exactly at its
  stated size and by the zero-fill descriptor covering that whole span.

## Open unknowns

- The precise runtime routine that loads kit/tone/pattern records into the zeroed banks
  after boot was not traced end to end; only the record-level copies (plain memory
  copies between a bank and a work buffer) are confirmed.
- The exact layout *within* the external NOR — where each sample bank, loop table and
  index starts — is not yet mapped; only its overall nature (PCM sample/wave store plus
  small tables, ~64 MiB, controller-accessed) is established.
