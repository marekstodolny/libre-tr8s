---
title: Kit and pattern data model — the SDRAM record banks
summary: A single static table names the firmware's data banks (SYS, PTN, KIT, TONE, PCMT), each a fixed-stride record array in SDRAM; the KIT record carries the 11 track tones and their effects, and the PTN record holds the step words the sequencer writes — the same step-word ids the step clock emits.
status: draft
sources:
  - our v3.00 firmware reconstruction (bank table + parameter dictionary + group resolvers)
  - docs/analysis/internals/step-clock.md
  - docs/analysis/internals/parameters.md
  - docs/analysis/internals/sample-playback.md
parent: Internals
grand_parent: Analysis
nav_order: 28
---

# Kit and pattern data model: the SDRAM record banks

The device's live state — the loaded kits, the patterns, the tone and sample tables — lives in a
set of **fixed-stride record banks** in SDRAM. One static table describes them all, and the whole
[parameter model](parameters.md) addresses into these records by group and id. This note maps the
banks and the two most important records: the **KIT** and the **PTN** (pattern). The step words a
pattern holds are the ones the [step clock](step-clock.md) reads when a step fires, so this is the
storage side of the sequencer play path.

Addresses are from the v3.00 ARM image (base `0x60000000`); they are evidence, not code. Record
field names are the device's own parameter names.

## The bank table (observed)

A table at `0x6008C2E0` holds one seven-word entry per bank: a name-string pointer, a zero, the
bank's total byte size, its record **count**, its record **stride**, its **SDRAM base**, and an
accessor object. For every entry the total equals count × stride exactly. In order:

| Bank | Count | Stride | SDRAM base | Total |
|------|------:|-------:|------------|------:|
| `SYS`  | 1     | `0x2F0`  | `0x603E6670` | `0x2F0`    |
| `PTN`  | `0x80` | `0x5FB8` | `0x60429D60` | `0x2FDC00` |
| `KIT`  | `0x80` | `0x520`  | `0x603E69B4` | `0x29000`  |
| `TONE` | `0x400`| `0x24`   | `0x60410914` | `0x9000`   |
| `PCMT` | `0x400`| `0x40`   | `0x60419AA0` | `0x10000`  |

So there are **128** pattern and **128** kit slots, **1024** tone entries, and **1024** PCM-table
entries ([PCMT](sample-playback.md) is the sample descriptor table). A record is reached as
`base + index × stride`; the group resolvers compute exactly that, bounding the index to the
bank's count. [observed]

## The KIT record (0x520 bytes, observed)

A kit record is `0x520` bytes. Its parameter-dictionary groups tile it byte-exactly, which is how
every field earns a name. The layout, in brief:

- **Header (`0x00`–`0x183`):** a 16-byte NAME; a master Level and master/slave group fields;
  eleven `u16` instrument-group assignments (BD, SD, LT, MT, HT, RS, HC, CH, OH, CC, RC) and their
  track names; then the kit-wide effect blocks — **Reverb**, **Delay**, **Master FX** (a type
  selector with a per-type parameter union), a **control / sidechain** block, and an **LFO** — plus
  user-select tables and per-track output assignments.
- **Eleven track-tone blocks (`0x184` + t×`0x34`, t = 0..10):** each begins with the **Tone id**
  (`u16` at `+0x00`, default 0, max `0x3FF`), then Tune, Decay, Level, Gain, Pan, Reverb Send,
  Delay Send, LFO switch/rate/depth, a category lock, and twenty-four PARAM slots.
- **Eleven control blocks (`0x3C0` + t×`0x20`, t = 0..10):** a Type, a Ctrl, and twenty-four PRM
  slots each.

The header (`0x184`) plus 11 × `0x34` plus 11 × `0x20` sums to exactly `0x520`. [observed] The
**Tone id** is the link from a kit track to a voice: it indexes the TONE bank, which resolves to a
PCM-table record and ultimately a stored sample (see [sample playback](sample-playback.md)). This
is the same kit-tone binding the sequencer relies on — a pattern step names no sample itself.

## The PTN record (0x5FB8 bytes, observed)

A pattern record is `0x5FB8` bytes: a `0x90`-byte **header**, then **ten variation blocks** of
`0x984` bytes each (`0x90` + k×`0x984`, k = 0..9). Each variation block is:

- an **accent mask** (`u16` at `+0x00`) and an **accent-weak mask** (`u16` at `+0x02`);
- then **608 step words** (`u32` each, `+0x04`..`0x984`).

The step words are addressed linearly: step word for track *t*, step *s* sits at block offset
`0x04 + 0x40×t + 4×s`, i.e. parameter id `0x420 + 16×t + s`. That is **exactly** the id the
[step clock](step-clock.md) reads when a step fires, and writes when a note is recorded live — the
two subsystems meet here. [observed]

608 step words is **38 tracks × 16 steps**, more than the 25 the printed pattern layout lists.
They fall in three bands: tracks 0–11 are the drum-voice trigger lanes (including TRIG), tracks
12–24 are the parameter-motion / "other" lanes, and tracks 25–37 are a third 13-track table the
printed layout treats as absent. That third table is zero in every factory pattern of v3.00; their
motion is in tracks 12–24. [observed]

## How a record is read (observed)

The readers route through the bank table. A pattern read (`0x6000E040`) takes the PTN entry,
copies the whole `0x5FB8`-byte record into a staging buffer, and a small header reader
(`0x6000E062`) pulls two bytes from it. The group resolvers for the KIT family return
`bank_base + kit×0x520 + block-offset` and bound the variation through a small byte map; the PTN
family resolves the same way with its own stride. The second core does not materialise any address
in these SDRAM record banks — the main-core parameter model owns them, consistent with the play
path sending CORE1 a note message rather than a pointer. [observed]

## Known / inferred / unknown

- **Known (observed):** the `0x6008C2E0` bank table and its five entries (SYS, PTN, KIT, TONE,
  PCMT) with counts, strides and SDRAM bases; the `0x520` KIT record field map and its eleven
  track-tone blocks (Tone id at the head of each, max `0x3FF`); the `0x5FB8` PTN record with a
  `0x90` header and ten `0x984` variations; the step-word tiling (`0x420 + 16×t + s`) that matches
  the step clock; the record read path.
- **Inferred:** that the third 13-track step band (tracks 25–37) is unused, as it is zero in all the
  factory patterns; that the KIT bank has a few extra `0x520` slots beyond the 128-record bank
  (a small overflow area seen after the main bank).
- **Unknown:** the full semantics of every PARAM/PRM slot in the kit track and control blocks; the
  exact contents of the SYS record; whether all ten pattern variations are user-reachable.
