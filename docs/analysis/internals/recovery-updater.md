---
title: Recovery updater
summary: "The update-mode firmware in boot SPI sector 0: where it lives, how it reads TR8S_UP.BIN tar members, and what it requires from an App1-only image."
status: draft
sources:
  - owner-side read-only dump of boot SPI flash sector 0 (0x00000..0x5FFFF)
  - clean-room analysis of the recovery updater image at flash 0x10000
  - hardware-verified flash of a template-free single-member usbdiag image (2026-12-21)
parent: Internals
grand_parent: Analysis
nav_order: 30
---

# Recovery updater

The update-mode firmware is not in the 16 KB mask boot ROM or in the main
application image. It is a separate encrypted image in **boot SPI flash sector 0
at `0x10000`**, with clear-header name `App0_UPD`, loaded at `0x60000000` and
using the same `0x60` clear header + payload + `0x40` clear trailer layout as
the application member (see
[the update container](../formats/update-container.md)). The image's clear
header records a payload of `0x408B0` bytes at flash `0x10060`; the member ends
at `0x50950`. This page describes the updater's behaviour in our own words.

## What it reads

At startup the updater looks for an update file on the mounted SD card or USB
volume (`TR8S_UP.BIN`, or `RPG42_UPA.BIN`) and also handles loose component
files on that volume. The update-file path is a plain tar archive:

- It walks 512-byte tar headers, strips any directory path to the member
  basename, reads the octal size from the tar header's size field, and advances
  to the next member after the 512-byte-padded data.
- It matches the member basename against the fixed component names below and
  processes each member independently. An unrecognised member fails the
  update; a recognised member that fails its own check sets the
  `update error !!` result.
- The tar itself needs no special trailer or variant beyond valid tar headers
  and correct member sizes.

Recognised member basenames:

| Basename | Handling |
|---|---|
| `rpg42_m0c0a_up.bin` | core 0 application member; checks size/trailer and writes the App1 region |
| `rpg42_c0u_up.bin` | C0U component; requires trailer prefix `Roland RPG42_C0U` |
| `rpg42_init_param.bin` | plaintext factory preset container (`INIT` wrapper) |
| `rpg42_ext_exec.bin`, `rpg42_c0l_up.bin` | extension / C0L components |
| `rpg42_wave.bin`, `rpg42_wave_bank…` | wave components |

## Requirements for an App1-only image

The important member in a public standalone image is
`rpg42_m0c0a_up.bin`. Its data is the `App1_Main` member described in
[the update container](../formats/update-container.md):

```
0x60 clear header | payload (0x26AFC0 bytes in v3.00) | 0x40 clear trailer
```

The updater checks the member before writing it:

- It derives the expected member length from the header's `+0x44` payload size
  (when the segment flag at `+0x4C` is 0), aligned to 16 bytes, plus the
  `0x40` trailer.
- It reads the **first 16 bytes of the trailer text** and requires them to
  equal `Roland RPG42_C0A` for the core 0 application member (or
  `Roland RPG42_C0U` for the C0U component). Any additional text after those
  16 bytes is our own build identification.
- The control word at `+0x54` may be `0` (plaintext/keyless); the boot loader
  handles that path directly, so re-encryption is not required.
- A member that fails the trailer-prefix or size check produces the
  `update error !!` screen.

The `rpg42_init_param.bin` member is **not required** when updating only the
application image. The updater processes whichever recognised members are
present; when `rpg42_init_param.bin` is absent it is skipped. A single-member
tar containing only `rpg42_m0c0a_up.bin` with `crypto_ctrl = 0` was flashed on a
v3.00 unit on 2026-12-21 and booted normally. The `INIT` preset member present
in stock updates is therefore optional stock data, not part of the application
image's contract.

## Template-free container used by the public build

The public standalone builder
([`src/cfw/tools/standalone_pack.py`](../../../src/cfw/tools/standalone_pack.py))
writes its own GNU/ustar tar (blocking factor 20) with:

- one member named `./_tmp/rpg42_m0c0a_up.bin`,
- an `App1_Main` clear header with our own build date/tool metadata, load
  address `0x60000000`, payload size `0x26AFC0`, payload CRC-32, and
  `crypto_ctrl = 0`,
- our payload padded with zeros to the stock App1 payload size,
- a `0x40` trailer carrying the required 16-byte `Roland RPG42_C0A` stamp
  prefix followed by our own build ID.

It copies no stock update template, no `App1_Main` payload bytes, no `INIT`
preset member, and no key material. See
[The USB diagnostic firmware](../../guides/usbdiag.md) for the build and flash
flow, and [Sub-CPU](sub-cpu.md) for unrelated panel runtime details.
