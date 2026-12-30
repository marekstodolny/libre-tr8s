---
title: The TR8S whole-unit backup container
summary: The TR8S full backup file — same container engine as .t8p, with five banks (SYS/PTN/KIT/TONE/PCMT), the user samples after them, and its load-time validation.
status: draft
sources:
  - clean-room analysis of the backup read/write path
  - cross-checked against the .t8p container and the live section-table map
parent: Formats
grand_parent: Analysis
nav_order: 2
---

# The `TR8S` whole-unit backup container

The TR-8S backup (written to `A:/ROLAND/TR-8S/BACKUP`) uses the **same container engine** as the
`.t8p` export described in [t8p-container.md](t8p-container.md). If you can read or write a `.t8p`
file, you can read or write a backup; four things differ:

- the magic is `TR8S` (not `T8P `);
- there are **5 sections, not 6**;
- the section set is `SYS, PTN, KIT, TONE, PCMT` — it has **no `NAME` and no `WAVE`**;
- an extra **`SMPL` block with the user samples** follows those five, and the header doesn't count it.

A backup stores the raw internal banks (system settings plus the pattern/kit/tone/PCMT banks) and
the whole user sample area. It does not store the human-readable name table, and it lays samples out
differently from an export, so it is not interchangeable with a pattern export.

## Header and entries — identical to `.t8p`

The `0x40`-byte header and the `0x20`-byte section entries have exactly the same layout and the
same CRC scheme as the `.t8p` container:

- header `0x00` magic `TR8S`; `0x08` section count (`5`); `0x38` CRC-32 of the entry table; `0x3C`
  CRC-32 of `header[0x00:0x3C]`;
- each entry: `+0x00` tag, `+0x08` size (`= count * stride`), `+0x10` count, `+0x14` stride,
  `+0x18` CRC-32 of payload, `+0x1C` CRC-32 of `entry[0x00:0x1C]`;
- payloads follow the entry table back to back, in entry order.

See [t8p-container.md](t8p-container.md) for the field-by-field tables; they are not repeated here.

## Section set and order

Payloads are written and read in this fixed order:

| idx | tag | stride | records in a full backup | contents |
|---|---|---|---|---|
| 0 | `SYS ` | `0x2F0` | 1 | global system-settings block |
| 1 | `PTN ` | `0x5FB8` | up to 128 | pattern records ([pattern-record.md](pattern-record.md)) |
| 2 | `KIT ` | `0x520` | up to 128 | kit records |
| 3 | `TONE` | `0x24` | up to 1024 | tone records |
| 4 | `PCMT` | `0x40` | up to 1024 | tone-to-sample descriptors |

The `SYS` section is unique to the backup — it does not appear in `.t8p` or `.t8k` — and holds a
single `0x2F0`-byte global settings record. (For the KIT/TONE/PCMT record layouts see
[kit-tone-pcmt-records.md](kit-tone-pcmt-records.md).)

### The `SMPL` block

After the five sections, a second routine (`0x60008C5E`) reopens the file and appends the user sample
area of the NOR flash. This is read from the v3.00 firmware. A backup made in an emulator has the size
it gives, but it has not been checked against a backup from a unit.

- The file is padded to a multiple of 16 bytes, then has a 32-byte entry followed by its data.
- The data is flash blocks 104 to 511: 408 blocks of 128 KiB, `0x3300000` bytes. The whole area is
  written, however many samples it holds.
- In the entry, `+0x08` is the size, `+0x10` the first block (`0x68`), `+0x14` the last (`0x1FF`), and
  `+0x18` the CRC-32 of the data. `+0x1C` is the entry's own CRC, as in the other sections.
- A full backup is 56,885,232 bytes. It fails if the card doesn't have room for the samples.

## Load-time validation and reject behaviour

The loader is strict and **aborts the whole load on the first failure**; it never skips a bad
record and continues. The checks, in order:

1. **Header.** The magic and the header CRC at `0x3C` are verified. A mismatch aborts.
2. **Each section entry.** The entry's own CRC at `+0x1C` is recomputed and compared; the payload
   CRC at `+0x18` is checked against the section data.
3. **Per-record sanity (PTN).** The first pattern record is sanity-checked: the kit link switch at
   `+0x72` must be `<= 1`, and the linked kit's number at `+0x12` must be in the range `1..128`.
   Out-of-range values abort the load.

On any failure the loader returns an error and **no bank is written** — the destination banks are
only overwritten once a section has passed its checks. This is the same conservative behaviour the
`.t8p` import path uses, and it is why a corrupted or hand-edited backup is rejected wholesale
rather than partially applied.

## Practical notes

- Because the engine is shared, the CRC rules in [t8p-container.md](t8p-container.md) apply
  unchanged: standard CRC-32, two header CRCs, per-entry and per-payload CRCs.
- The 12 bytes at `0x20..0x2B` identify the unit that wrote the backup, and are written by the same
  routine as in a `.t8p`. A backup and an export with different values came from different units, or
  one is the factory data. See [t8p-container.md](t8p-container.md) before sharing a backup.
- To round-trip a backup, you need the header/entry CRC machinery, the five record layouts, and the
  `SMPL` block copied unchanged. No name table is involved.
