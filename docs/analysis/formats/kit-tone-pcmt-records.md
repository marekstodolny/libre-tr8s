---
title: KIT, TONE and PCMT records
summary: Layout of the kit record (0x520), the tone record (0x24) and the PCMT tone-to-sample descriptor (0x40), including the zero-in-ROM / populated-in-export nuance.
status: draft
sources:
  - clean-room analysis of the kit/tone/pcmt banks and the parameter catalog that names their fields
  - cross-checked against the device .tsv exports and real .t8p sample descriptors
parent: Formats
grand_parent: Analysis
nav_order: 4
---

# KIT, TONE and PCMT records

These are the three fixed-size records carried by the `KIT `, `TONE` and `PCMT` sections of a
`.t8p` export ([t8p-container.md](t8p-container.md)) and the backup
([backup-container.md](backup-container.md)). Field names come from the firmware's own
parameter catalog (the same names that head the `.tsv` columns); offsets and widths are confirmed
by the record strides and the `.tsv` column order. All integers are little-endian.

## KIT record (`0x520` = 1312 bytes)

A kit is a header followed by two tiled arrays — eleven instrument slots and eleven instrument-FX
slots, one per voice (BD, SD, … RC).

| offset | size | region |
|---|---|---|
| `0x000` | 16 | name (space-padded ASCII) |
| `0x010` .. `0x183` | 372 | common/header block |
| `0x184` .. `0x3BF` | 11 × `0x34` | `INST_01` .. `INST_11` instrument blocks |
| `0x3C0` .. `0x51F` | 11 × `0x20` | `INST_FX_01` .. `INST_FX_11` instrument-FX blocks |

The tiling is exact: `0x184 + 11*0x34 = 0x3C0`, and `0x3C0 + 11*0x20 = 0x520` = the record size.

**Common/header block (`0x010`..`0x183`).** Kit-wide parameters: level, master/slave group, the
instrument group selection, and the reverb (REV), delay (DLY), master-FX (MFX), external-input
(EXT_IN), LFO, control (CTRL), output (OUT) and reference (REF) sub-blocks. This region is the
first ~167 columns of the kit `.tsv`.

**Instrument block (`0x34` = 52 bytes each).** Per-voice synthesis parameters, beginning with a
2-byte `Tone` field (an index into the tone bank) followed by single-byte scalars:
`Tune`, `Decay`, `Level`, `Gain`, `Pan`, `Reverb Send`, `Delay Send`, `LFO Sw`, `LFO`,
`LFO Depth`, `Category Lock`, a few reserved bytes, then `PARAM00`..`PARAM23`. Reserved/pad bytes
fill the block out to `0x34`.

The `Tone` field is at block `+0x00` (confirmed against code): the firmware's voice setup and the
user-sample collector both read this one 2-byte value per instrument, at block offset `+0x00`, with
the record's `0x34` stride. Its value is partitioned — values below `0x270` are internal (ROM)
tones, `0x270`..`0x3FF` are user-sample references, and `0x400` or above means "no tone assigned".
[observed]

**Instrument-FX block (`0x20` = 32 bytes each).** `Type`, a few reserved bytes, `Ctrl`, then
`PRM00`..`PRM23`, with a few pad bytes to `0x20`.

Kit records carry no in-record checksum; validation of a loaded kit is done at the container level
(name/range checks), not by a CRC inside the record.

## TONE record (`0x24` = 36 bytes)

A tone names a user sample and carries a few classification bytes. In a `.t8p`/backup there is one
TONE record per sample, in the same order as the matching PCMT and WAVE items.

| offset | size | field | notes |
|---|---|---|---|
| `0x00` | 16 | name | space-padded ASCII |
| `0x10` | 1 | Category | |
| `0x11` | 1 | Type | |
| `0x12` | 1 | Loop | loop on/off |
| `0x13` | 1 | reserved | |
| `0x14` .. `0x23` | 16 | reserved / pad | zero |

## PCMT record (`0x40` = 64 bytes)

PCMT is the descriptor that ties a tone to its sample data. One PCMT record exists per sample, in
the same order as TONE and the `WAVE`/`SMPL` blocks ([wave-samples.md](wave-samples.md)).

| offset | size | field | notes |
|---|---|---|---|
| `0x00` | 4 | Address | sample pool address, left plane / mono |
| `0x04` | 4 | Address Right | sample pool address, right plane |
| `0x08` | 4 | Size | plane size in bytes, `2 * (End Max + 1)` |
| `0x0C` | 4 | Start | first sample, counted in samples, not bytes; 0 after an import |
| `0x10` | 4 | End | last sample, included |
| `0x14` | 4 | End Max | last sample there is |
| `0x18` | 4 | Sampling Frequency | `44100` in practice |
| `0x1C` | 1 | Channel | 1 mono, 2 stereo |
| `0x1D` | 1 | Gain | e.g. `-18 dB` |
| `0x1E` | 2 | reserved | |
| `0x20` | 16 | TONE_ID × 4 | four `u32` tone-id words (see cross-source note) |
| `0x30` | 16 | reserved | |

For a mono import, `Address` and `Address Right` are the same, and the flash holds the sound once. Seen in
an emulator running v3.00, with a half-second mono WAV and a quarter-second stereo one, both at 44.1 kHz.

### Important: `+0x00..0x1B` are zero in ROM presets but populated in an export

This region behaves differently depending on where the record comes from, and **both are correct**
— do not describe these bytes as simply "unused":

- **In the ROM/factory preset banks**, `+0x00..0x1B` (Address, Address Right, Size, Start, End,
  End Max, Sampling Frequency) are **all zero**. They are RAM wave-memory pointers/counts that the
  firmware fills in only when a sample is actually loaded, so a preset that ships without resident
  sample data leaves them zero.
- **In a `.t8p`/backup export of a unit that holds samples**, the very same fields carry real wave
  descriptor values: the plane start/end addresses in the sample pool, the plane byte count at
  `+0x08`, a `Sampling Frequency` of `44100` at `+0x18`, and so on. In that context `+0x0C`/`+0x10`
  are read as the loop-frame start/end for the sample (loop end = `plane_bytes/2 − 1`, i.e. the
  last frame, for non-looping samples). See [wave-samples.md](wave-samples.md) for how these line
  up with the audio.

So an implementation that reads an export will find these fields meaningful, while one that reads a
raw factory bank will find them zero. Both are valid states of the same record.

### Cross-source note on `+0x1C..0x1F`

Two code paths read these four bytes differently, and both readings are of the **same bytes**:

- the **parameter catalog** reads them as scalar fields — `Channel` (u8, `+0x1C`), `Gain`
  (u8, `+0x1D`) and two reserved bytes (`+0x1E..0x1F`); this is the reading used in the table
  above and matches the `.tsv` column order;
- the **wave-container** code reads the same four bytes as a single `u32` **format-flags** word.

Neither reading contradicts the other — they are two interpretations of one 32-bit field. The
scalar `Channel`/`Gain` naming is the authoritative semantic; the u32 format-flags reading is
noted so you are not surprised to see the field consumed whole on the wave path.

### Cross-source note on `+0x20`

The parameter catalog names `+0x20..0x2F` as four `TONE_ID` words. Separately, the raw bytes of
this region in real exports have been observed to equal the 12-byte unit id from the container header
(see [t8p-container.md](t8p-container.md)) plus a small counter. These two readings describe the
**same bytes**; the catalog field name (`TONE_ID`) is the authoritative semantic. It follows that a
sample's record can identify the unit too, so zeroing the header alone may not be enough before
sharing an export. Whether the firmware needs `TONE_ID` to be unique is not known.
