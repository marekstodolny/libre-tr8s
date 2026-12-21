---
title: The firmware update container and its App1 header
summary: The TR8S_UP update file's application member (App1_Main) — its clear header fields, and the whole-image CRC-32 at +0x50 that is the firmware's image-level integrity value.
status: draft
sources:
  - clean-room analysis of the update container's clear header and trailer
  - owner-side round-trip of a v3.00 update (decrypt / CRC / re-encrypt) against the decrypted image
parent: Formats
grand_parent: Analysis
nav_order: 9
---

# The firmware update container and its App1 header

A TR-8S firmware update file (`TR8S_UP.bin`) is a plain **tar** of members. The one that matters
here is **`App1_Main`** — the ARM application image for the main CPU. Its payload is **encrypted**
(see [firmware-image-and-encryption.md](../../concepts/firmware-image-and-encryption.md) for what
can and cannot be said about that, and for the legal boundary); this page describes the member's
**clear framing** and, in particular, the field that turns out to be the firmware's **image-level
integrity value**. The outer tar framing is handled by the committed
`src/formats/update-container/update_container.py`.

## App1_Main member layout

```
0x00                         0x60            0x60 + payload_size        + 0x40
+----------------------------+----------------+--------------------------+
| clear header (0x60 bytes)  | payload        | clear trailer (0x40)     |
+----------------------------+----------------+--------------------------+
```

The **header and trailer are in the clear**; only the payload between them is encrypted. That
placement is the whole point of the integrity value below: a stage that holds the *decrypted*
payload can check it, but nothing inside the encrypted image can reach around to its own header.

### Header fields (observed)

All multi-byte values are little-endian. Values in the right column are from a v3.00 update.

| offset | size | field | v3.00 |
| --- | --- | --- | --- |
| `0x00` | 16 | member name (ASCII, NUL-padded) | `App1_Main` |
| `0x10` | 16 | build date (ASCII) | `2023/08/29 15:44` |
| `0x20` | 8 | packer tool version (ASCII) | `0.010001` |
| `0x28` | 4 | **load address** — where the payload runs | `0x60000000` |
| `0x44` | 4 | **payload size** (bytes) | `0x26AFC0` |
| `0x50` | 4 | **CRC-32 of the decrypted payload** | `0xE63B9547` |
| `0x54` | 4 | **crypto-control word** — encrypted flag + key slot/mode (decoded below) | `0xB6020001` |

### Trailer

The `0x40`-byte clear trailer is: 12 zero bytes, then a **CRC-32 over `header + payload + those 12
zero bytes`**, then the firmware build string (e.g. `Roland RPG42_…VER.3.00…`). This CRC covers the
*encrypted* payload bytes as they sit in the file — a file-integrity check on the container — and
is distinct from the image CRC at `+0x50`.

## The image-level integrity value (`+0x50`) — observed

Header `+0x50` is the **CRC-32 (standard zlib / ISO-HDLC) of the whole decrypted payload**, i.e. of
the exact bytes that run at the load address. On v3.00 this was verified from both ends on an
owner's own unit's update:

- the decrypted payload is `0x26AFC0` bytes (matching `+0x44`) and runs at `0x60000000` (`+0x28`);
- its CRC-32 is `0xE63B9547`, **equal to the value stored at `+0x50`**.

Because `+0x50` lives in the clear header, **outside** the encrypted payload, only a stage that has
already decrypted the image can compute this CRC and compare it. This is the firmware's
**image-level** integrity value: one CRC-32 over the entire application image, held next to the
image rather than inside it.

This is a different mechanism from the per-file CRC-32s in the content containers
([.t8p](t8p-container.md), [backup](backup-container.md)) and from the CRC the import path checks on
load — those protect *data files*, not the application image.

## What checks it, and when

**The application image does not check itself.** Its entry path at `0x60000000` — the first code to
run — was traced (observed): it sets up the Cortex-M core (an AIRCR priority-grouping write with the
`0x05FA` vector key, plus `BASEPRI`/`MSP` setup), runs a DMA-driven scatter-load that copies and
zeroes memory regions, writes `VTOR = 0x01000000`, then branches to the reset handler in
tightly-coupled memory (`0x010047A5`). No instruction on that path — nor its direct DMA and init
callees — computes a checksum or hash over the image or compares one against a stored value, and the
CRC hardware is not touched on this path. (The entry makes one further init call into TCM before the
hand-off; that routine was spot-checked, not exhaustively traced.) So whatever rejects a modified
image sits **outside** the image — consistent with `+0x50` living in the clear header.

**Who compares `+0x50`, and when** is outside `App1_Main` (which cannot see its own container).
The boot SPI sector-0 recovery updater (`App0_UPD`, flash `0x10000`) handles the update-file tar
and writes the application region; its member checks require the App1 trailer text to start with
`Roland RPG42_C0A` and accept the plaintext control word (`+0x54 = 0`). The separate first-stage
loader that boots App1 also verifies the payload CRC. See
[Recovery updater](../internals/recovery-updater.md) for the updater's member handling and why an
App1-only update is valid.

See [open-questions.md](../open-questions.md) ("Boot-time integrity check") and
[firmware-image-and-encryption.md](../../concepts/firmware-image-and-encryption.md).

## The crypto-control word (`+0x54`), and unencrypted images

The word at `+0x54` tells the loader how to treat the payload. It decodes as:

| bits | meaning | v3.00 |
| --- | --- | --- |
| `0x000000FF` | **encrypted flag** — `1` = payload is encrypted; otherwise plaintext | `0x01` |
| `0x00FF0000` | cipher mode — used only when encrypted | `0x02` |
| `0xFF000000` | key-table slot index — used only when encrypted | `0xB6` |

When the encrypted flag is **not `1`**, the loader treats the payload as a **plaintext image** and
loads it verbatim — no key, no decryption step. This is an **intended loader path**, not a defeat
of the encryption (there is none to defeat on this path); it is confirmed on hardware (see
[Running your own firmware](../../concepts/firmware-image-and-encryption.md#running-your-own-firmware)).

### Building a loadable plaintext image

An owner can therefore build a firmware image their own unit will load **without any key**, from a
plaintext payload they supply:

1. **Payload** — your own ARM image. This project ships none; bring your own. Length a multiple of 8.
2. `+0x44` = payload length.
3. `+0x50` = CRC-32 of the payload (the image-level value described above).
4. `+0x54` = crypto-control word with the **encrypted flag clear** (plaintext).
5. **Trailer** — recompute the CRC-32 over `header + payload + 12 zero bytes`.
6. Repack the tar with the committed `update_container.py`, then flash through the unit's update
   mode (SD card removed; hold the relevant key while powering on; the unit exposes a small FAT
   staging volume to copy the file onto).

No manufacturer key, no encrypted or decrypted Roland image, and no decryption step is involved —
the payload is yours and the path is plaintext. (Producing a *decrypted copy of the stock* firmware
to base an image on is a separate matter, governed by the
[key / legal boundary](../../concepts/firmware-image-and-encryption.md#keys-and-the-legal-boundary),
and is not covered here.)

## Consequence for a modified image

A modified **encrypted** payload needs **both** a recomputed `+0x50` (CRC-32 of the new plaintext)
**and** a recomputed trailer CRC, then re-encryption, or a stage that checks `+0x50` will reject it
before the image runs. (A plaintext image, per the crypto-control word above, skips the
re-encryption step but still needs both CRCs correct.) A no-change rebuild is byte-identical to the
original, which is how the container layout and every checksum field above were confirmed. This
explains why edits that skipped a correct repack never booted, while a minimally-patched,
correctly-repacked image ([debug-menu.md](../internals/debug-menu.md)) did.
