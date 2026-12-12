---
title: Sample storage — the external NOR flash and its driver
summary: The PCM sample/wave store is an external ~64 MiB NOR flash, not flat-mapped into the address space; the main core reaches it through a controller port and a standard CFI command set — word reads, buffered page programming, and whole-device erase/program service paths.
status: draft
sources:
  - our v3.00 firmware reconstruction (TCM flash cluster + main-image callers)
  - docs/analysis/internals/peripheral-blocks.md
  - docs/analysis/internals/sample-playback.md
parent: Internals
grand_parent: Analysis
nav_order: 27
---

# Sample storage: the external NOR flash and its driver

The TR-8S keeps its PCM sample/wave data in an **external NOR flash** of roughly 64 MiB. That
flash is **not** flat-mapped into the CPU address space — nothing reads a sample by simply
dereferencing a pointer into it. Instead the main core drives a flash **controller** with a
command protocol and copies data a word at a time. This note covers the storage side (read,
program, erase); the playback side — how a stored sample becomes audio — is in the
[sample playback](sample-playback.md) note.

Addresses below are from the v3.00 ARM image (base `0x60000000`) and the relocated second-core
module (`0x0100xxxx`); they are evidence, not code.

## Geometry (observed)

The store is organised as **512 sectors of 128 KiB** (`0x20000` bytes). A sector's base is its
index shifted left by 17 — sector *i* starts at `i << 17`. Within the flash's own address space
the device base is `0x10000000`. [observed] The bulk routines confirm the 512-sector count
directly: they loop sector bases `i << 17` for `i` in `0..511`.

## How the main core reaches it (observed / inferred)

The flash **driver** is a cluster of routines in the second-core/TCM module, roughly
`0x0100F600`–`0x0100FB2A`. The main image does not call them directly: each entry is reached
through a short `movw`/`movt`/`bx` **veneer** (around `0x60079C70`–`0x60079C92`), so a plain
caller scan of the driver bodies finds nothing. [observed]

The controller itself is the `0x41100000` block — an address / data / status port
(`+0xE0` address, `+0xE4` data, `+0xE8` status). The same block sits at the base of the
second-core aperture window, so it doubles as the main core's path to the DSP side; whether the
flash port and the DSP interface are literally one shared port is tracked as an
[open question](../open-questions.md). [observed/inferred] For the storage driver's purposes it
behaves as a CFI-style NOR command interface.

## The command set (observed)

The driver speaks a standard CFI / AMD-style NOR command protocol: a two-cycle **unlock**
(`0xAA` to offset `0x555`, `0x55` to `0x2AA`) precedes each command, and the device is returned to
array mode with an `0xF0` reset. The commands seen:

- **Read** — word at a time, no command cycle (array mode).
- **Buffered page program** — `0x25` (write-to-buffer) with a word count, the data words at
  consecutive halfword indices, then `0x29` (program-buffer-to-flash) at the page base.
- **Sector/whole-device erase** — `0x80` then `0x30`.
- **Byte/word program (service sweeps)** — `0xA0` before each written word.

Programming completion is read back by **DQ7 / DQ5 polling** — comparing the data-bit-7 readback
against the expected bit while watching the DQ5 timeout bit — rather than by a status register.
[observed]

## Programming a page (observed)

A 128 KiB page is written as **256 chunks of `0x200` bytes**. The page writer (near
`0x600085BE`) steps a byte offset from `0` to `0x20000` in `0x200` strides; for each chunk it
hands the device base, the byte offset, a pointer into a RAM **staging buffer**, and the count to
the buffered-program routine (`0x0100F650`), which halves the count to 256 halfwords, issues the
`0x25` buffer-fill, and confirms with `0x29`. The staging buffer is the context block at
`ctx+0x810`. [observed] A second context field that looks like a data pointer (`ctx+0x40810`) is
computed but then dropped by the program routine, so it is **not** the data source — a detail
worth stating because it is an easy mis-read. [observed]

After each chunk the writer calls a **program-verify** step (`0x0100F67E`) that polls the last
halfword of the chunk against its expected data bit. The erase side uses a three-state
(busy / done / timeout) status helper; the program-verify path appears to call a **two-state**
helper (busy / done) in its place, which would mean a DQ5 *programming* timeout is read as
"done" rather than as a failure. This is a code-shape observation, not a confirmed runtime fault,
and it is flagged here as something to check on hardware rather than asserted. [inferred]

## Bulk / service paths (observed)

Three whole-device operations exist, each a thin stub that loads the device base and tail-calls a
TCM body behind a `0xC0`-prefixed unlock:

- **Blank check** — reads one halfword at each of the 512 sector bases and reports whether any is
  non-zero.
- **Chip erase** — `0x80`/`0x30` at address 0, then an `0xF0` reset.
- **Chip zero-fill program** — writes `0x00` to each sector base with `0xA0`.

Two of the three have exactly one caller; the chip zero-fill stub has **no** caller or literal
reference in v3.00, so it reads as a factory / service entry or dead code. The `0xC0` prefix they
share is not otherwise classified. [observed]

## Known / inferred / unknown

- **Known (observed):** the store is external NOR, ~64 MiB, 512 × 128 KiB sectors (base `i<<17`),
  device base `0x10000000`, reached through the `0x41100000` controller via veneered TCM driver
  routines; the CFI command set (unlock, `0x25`/`0x29` buffered program, `0x80`/`0x30` erase,
  `0xA0` word program, DQ7/DQ5 polling); the 256 × `0x200`-byte page-write loop and the
  `ctx+0x810` staging buffer; three whole-device service operations.
- **Inferred:** that the `0x41100000` flash port and the second-core/DSP interface are one shared
  port (see the open question); that the program-verify path's two-state status helper would let a
  DQ5 programming timeout pass as success — a code-shape reading, unconfirmed.
- **Unknown:** the meaning of the `0xC0` command prefix on the bulk paths; whether the unreferenced
  chip-program stub is reachable at all on a shipping unit; the exact device part and its full CFI
  parameter table.
