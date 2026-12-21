---
title: Mask boot ROM
summary: The factory boot ROM the application SoC starts from — where it sits, what it is responsible for, and why the decryption key it uses never reaches software-visible RAM.
status: draft
sources:
  - our own decrypted app image (addresses only); the application-side boot hand-off and VTOR use
parent: Internals
grand_parent: Analysis
nav_order: 19
---

# Mask boot ROM

The application SoC does not begin executing in the updatable firmware image. It begins in a
small **factory mask ROM** — fixed when the chip is manufactured, not field-updatable — and only
later hands control to the ARM application at `0x60000000`. This page records what can be said
about that ROM from the **application side** alone: its address, its responsibilities, and one
consequence that matters for owners. It contains no ROM contents, no key, and no method for
reading either — see [Firmware update container and encryption](../../concepts/firmware-image-and-encryption.md).

## Where it is

| region | role |
|--------|------|
| `0x01200000` (a small, fixed span) | mask boot ROM — first code after reset |
| `0x60000000` | the updatable ARM application image (what this project analyses) |

The application image's own early code **references the boot ROM region and reprograms `VTOR`**
to move the vector table from ROM to application space as part of start-up. That hand-off — ROM
first, application second — is observed from the application side; the ROM's internal layout is
not documented here.

## What it is responsible for

- **Reset and early bring-up.** The ROM holds the power-on vector table and the earliest chip
  initialisation, before any updatable code runs. *(observed: the application boot path assumes
  this work is already done.)*
- **Firmware-image decryption setup.** The encrypted application payload (see the
  [container and encryption](../../concepts/firmware-image-and-encryption.md) page) is made ready
  by the ROM together with the on-chip crypto engine during this early window — not by the
  application. *(inferred: the application contains no code that applies the image key.)*
- **Hand-off** to the application entry, after which the RTOS and the Roland application take
  over (see [RTOS tasks](rtos-tasks.md) and [boot in open questions](../open-questions.md)).

## Why the key never reaches software RAM

The firmware-decryption key the ROM uses is applied **during this early boot window, before any
application code executes.** A direct consequence, and the useful fact for an owner:

> the key is **never placed in software-visible SDRAM or SRAM**, so a memory snapshot of the
> *running application* cannot contain it.

This is consistent with the project's wider stance: the key material lives on the boot path /
silicon, which is why the community's key recovery for this hardware family is **hardware-level
work on units one owns**, not a software memory leak. The key table itself is **shared across the
BMC / ESC2 SoC family** — the same reason firmware tools for one device apply to its siblings — as
described in [Related devices](../../concepts/firmware-image-and-encryption.md#related-devices--the-same-application-soc).

The shared-mask-ROM claim is not inference: the TR-8S's factory boot ROM is **identical to the one
publicly documented for the MC-101** in edco's `edco/mc-101-re` project, which we cross-referenced
and reproduced on a unit we own. See
[Running your own firmware](../../concepts/firmware-image-and-encryption.md#running-your-own-firmware).

## Recovery updater in boot SPI sector 0

The update-mode firmware is a separate image in the boot SPI flash sector 0 at `0x10000`
(clear-header name `App0_UPD`, payload `0x408B0` bytes, loaded at `0x60000000`). It is encrypted
with the same `0x60` header + payload + `0x40` trailer member layout as the application member, and
it is the code that consumes `TR8S_UP.BIN` tar files. Its member handling and the App1-only
requirements are documented in [Recovery updater](recovery-updater.md); the mask ROM's job remains
the normal flash-boot hand-off to App0 described above.

## Open

- Which boot condition selects the `App0_UPD` recovery/update path, and the exact division of
  labour between the mask ROM at power-on and the update path (which stage performs which part of
  the image decryption) is still **open** — tracked in
  [open questions](../open-questions.md). This page does not settle it.
