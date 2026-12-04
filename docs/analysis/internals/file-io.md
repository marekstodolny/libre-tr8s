---
title: File I/O layer (the stdio-like file API)
summary: The firmware's own stdio-style file layer — open/read/write/seek/close over a single FAT volume — that every backup, export and import path sits on top of, plus the USB mass-storage task that mounts the volume.
status: draft
sources:
  - our own decrypted v3.00 app image (addresses only)
parent: Internals
grand_parent: Analysis
nav_order: 19
---

# File I/O layer (the stdio-like file API)

The higher-level paths in these notes — the [export path](export-path.md), the
[import path](import-path.md), and the device's own backup/restore — do not talk to the FAT
filesystem directly. They all go through one small **stdio-style file layer**: a handful of
functions that look and behave like C `fopen`/`fread`/`fwrite`/`fseek`/`fclose`. This note
maps that layer, because it is shared infrastructure rather than belonging to any one feature.

All observations come from static analysis of the v3.00 ARM image (Thumb/ARMv7-M, SDRAM load
base `0x60000000`). Nothing was executed on hardware for this note.

## The API

Five functions form the layer. Addresses are from our own image; the names are ours, assigned
from how each behaves at its call sites.

| role | address | shape | notes |
|---|---|---|---|
| **open** | `0x60057D40` | `(path, mode) → handle` | returns a handle object, or `0` on failure. [observed] |
| **read** | `0x60057D94` | `(buffer, size, count, handle) → count` | `fread`-like. [observed] |
| **write** | `0x60057E24` | `(buffer, size, count, handle) → count` | `fwrite`-like; returns the element count written. [observed] |
| **seek** | `0x60057DAA` | `(handle, offset, whence)` | repositions the file cursor. [observed] |
| **close** | `0x60057D04` | `(handle)` | flushes and releases the handle. [observed] |

The **mode** argument is a short string, parsed by a helper at `0x6005C7C8` into an internal
flag word much as the C library parses `"r"`/`"w"`/`"rb"`. The write/create mode resolves to an
internal value of `1`. [observed] (One mode-flag bit, decided around `0x60061D86`, distinguishes
create-and-truncate from plain-open; its exact meaning is not yet pinned. [unknown])

Because the signatures mirror C stdio so closely, the most likely origin is a thin wrapper over a
third-party FAT library (the sizes-and-count calling convention is the FatFs `f_read`/`f_write`
idiom). [inferred]

## One volume, one namespace

The firmware addresses storage as a **single FAT volume named `A:/`**. There is no second drive
letter in the image's path strings — the SD card and the USB mass-storage target share the same
`A:/` namespace rather than appearing as separate `B:/` / `0:/` volumes. [observed] Device data
lives under a fixed tree below it (`A:/ROLAND/TR-8S/…`); the set of standard subdirectories is
held in a **directory table at `0x6008C36C`** that the file paths are built from. [observed]

## Bringing the USB volume up

When a USB drive is the target, a dedicated task mounts it before the file layer can reach it.
The **`UhMscWrp`** task — a USB-**H**ost **M**ass-**S**torage **Wr**a**p**per — has its entry at
`0x6004AFD8` and is created through a wrapper at `0x6004B31A`. [observed] It is the host-side
counterpart that enumerates an inserted drive and backs the `A:/` volume with it, so that the
same open/read/write/close calls work whether the file is on the SD card or on USB. [inferred]

## Who sits on top of it

- The [export path](export-path.md) container/`.tsv`/List writers open an output file through
  `0x60057D40`, append through `0x60057E24`, and finish with `0x60057D04`.
- The [import path](import-path.md) reads through `0x60057D94` after the same open.
- The device's backup/restore uses the same five entry points.

Keeping this layer documented separately avoids re-deriving it in each of those notes: it is one
file abstraction, reused.

## Known / inferred / unknown

- **Known (observed):** the five stdio-style entry points and their calling shapes; the
  write/create mode value `1` and the mode parser at `0x6005C7C8`; the single `A:/` FAT volume
  with a fixed `A:/ROLAND/TR-8S/…` tree and the directory table at `0x6008C36C`; the `UhMscWrp`
  USB-host mass-storage task that mounts the USB-backed volume.
- **Inferred:** that the layer wraps a FatFs-style third-party library (from the signatures); that
  `UhMscWrp` is what backs `A:/` with an inserted USB drive.
- **Unknown:** the exact meaning of the create-vs-truncate mode bit decided at `0x60061D86`.

See also: [Export path](export-path.md), [Import path](import-path.md), and
[RTOS tasks](rtos-tasks.md) (where a task like `UhMscWrp` sits among the others).
