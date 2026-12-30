---
title: The WAVE section and SMPL sample blocks
summary: The WAVE sample container in a .t8p export — the SMPL block format, planar stereo 16-bit PCM, and how PCMT descriptors map to each block.
status: draft
sources:
  - clean-room analysis of the WAVE/SMPL container in a real .t8p export
  - cross-checked against the parallel PCMT and TONE sections
parent: Formats
grand_parent: Analysis
nav_order: 6
---

# The `WAVE` section and `SMPL` sample blocks

When a `.t8p` export includes user samples, the `WAVE` section holds the audio. It is the last
section in the container ([t8p-container.md](t8p-container.md)) and is unusual: it has **no inner
container header, no name table and no checksum** — the `WAVE` entry's payload-CRC field in the
section table is `0`. The section is simply a flat run of `SMPL` blocks, one per sample, ending
exactly at the section's end.

By itself the `WAVE` section carries neither names nor lengths; it can only be interpreted
alongside the parallel `PCMT` descriptors and `TONE` names.

## `SMPL` block

| offset | size | field | notes |
|---|---|---|---|
| `+0x00` | 4 | magic | ASCII `SMPL` |
| `+0x04` | 4 | alloc | payload bytes that follow (header excluded); a multiple of `0x20000` |
| `+0x08` | 8 | block id | per-sample id/serial; meaning not resolved |
| `+0x10` | `alloc` | payload | audio data, then zero padding (see below) |

Blocks are concatenated with no gaps. Because the `0x10`-byte header precedes each payload and
`alloc` is a multiple of `0x20000` (128 KiB), successive block starts are offset by
`0x10` modulo `0x20000`. You can locate every block either by walking `0x10 + alloc` from one block
to the next, or by scanning for the `SMPL` magic.

## Payload: planar stereo 16-bit PCM

The payload is **two channel planes, planar (not interleaved)**, followed by zero padding up to
`alloc`:

```
+0x10            plane 0 : plen bytes, 16-bit signed little-endian PCM
+0x10 + plen     plane 1 : plen bytes, same format
+0x10 + 2*plen   zero padding up to alloc (0x20000 granularity)
```

where `plen` is the per-plane byte count taken from the matching PCMT descriptor (`Size`,
PCMT `+0x08`). So:

- frames per plane = `plen / 2`;
- `alloc = ceil(2*plen / 0x20000) * 0x20000` (rounded up to the 128 KiB granule);
- sample rate is 44100 Hz; duration = `frames / 44100`.

The data is genuine 16-bit PCM (the low bytes are fully used, not an 8-bit value widened). Mono
sources are still stored as two planes; their two planes are near-duplicates.

Plane 0 is most likely the left channel. Importing a stereo WAV in an emulator running v3.00 puts the
left channel first in the sample flash, with `Address` pointing to it and `Address Right` to the other.
This wasn't checked in an export.

## The `PCMT` ↔ `WAVE` relationship

Metadata for each `SMPL` block lives in the `PCMT` section — one `0x40`-byte descriptor per block,
**in the same order**. The names live in the `TONE` section, likewise parallel. So for sample
index `i`:

```
TONE[i]  (name)   ↔   PCMT[i]  (descriptor)   ↔   WAVE block i  (audio)   =  user sample US(i+1)
```

From the PCMT descriptor you get everything needed to carve the audio (see
[kit-tone-pcmt-records.md](kit-tone-pcmt-records.md) for the full record):

- `Size` (`+0x08`) = `plen`, the per-plane byte count — this is how you split the payload into its
  two planes;
- `Start`/`End` (`+0x0C`/`+0x10`) = loop-frame boundaries in an export; for a non-looping sample
  the loop end equals the last frame (`plen/2 − 1`);
- `Sampling Frequency` (`+0x18`) = 44100;
- the pool addresses at `+0x00`/`+0x04`.

Only samples that actually loop carry a loop window inside the plane; the rest have their loop
start and end both pinned to the last frame.

## Unknowns

- the 8-byte per-block id at `+0x08`;
- whether an export keeps the flash's order, left first;
- the exact purpose of the `0x20000` granule padding;
- a couple of per-record constants in the PCMT descriptor whose meaning is unconfirmed — note
  that the four bytes at PCMT `+0x1C..0x1F`, which the parameter catalog names `Channel`/`Gain`
  plus reserved, are read on this wave path as a single `u32` format-flags word; both are
  readings of the same bytes (see [kit-tone-pcmt-records.md](kit-tone-pcmt-records.md)).

None of these block the core task: with the PCMT `Size` field you can split each `SMPL` payload
into two 16-bit PCM planes at 44100 Hz and pair it with its TONE name.
