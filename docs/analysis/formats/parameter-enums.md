---
title: Parameter enumerations
summary: "The symbolic values (tone types, categories, pad colours, effect types and more) observed in the debug-menu parameter dumps, as raw-to-label tables, with the caveat that they are a partial view."
status: draft
sources:
  - our parameter dumps from a real unit (1,024 tones, 128 kits, 128 patterns), as tab-separated tables with `display (raw)` cells
parent: Formats
grand_parent: Analysis
nav_order: 8
---

# Parameter enumerations

The [TSV export](tsv-export.md) prints each enumerated parameter as a label with its raw value in
parentheses, for example `FM (3)`. This page collects the labels seen in those dumps.

**Read these as a partial view.** The tables list only raw values that occurred in the dumped
data: 1,024 tones, 128 kits and 128 patterns. A raw value missing from a sequence is not evidence
that it is invalid on the unit, only that nothing in the dump used it. Column numbers are 0-based
positions in the dump; header names repeat, so the position is what identifies a column. All
entries are **observed**.

## Tone

**`CMN:Type` (column 3)**

| Raw | Label |
|---:|---|
| 0 | `NO_ASSIGN` |
| 1 | `ACB` |
| 2 | `PCM` |
| 3 | `FM` |
| 4 | `FMMOD` |
| 5 | `ACBMOD` |

**`CMN:Category` (column 2)**

| Raw | Label | Raw | Label | Raw | Label |
|---:|---|---:|---|---:|---|
| 0 | `IMPORT` | 8 | `PERC1` | 16 | `SYNTH2` |
| 1 | `BD` | 9 | `PERC2` | 17 | `BASS` |
| 2 | `SD` | 10 | `PERC3` | 18 | `SCALED` |
| 3 | `TOM` | 11 | `PERC4` | 19 | `CHORD` |
| 4 | `RS` | 12 | `PERC5` | 20 | `OTHERS` |
| 5 | `HC` | 13 | `FX/HIT` | 21 | `USER1` |
| 6 | `CH/OH` | 14 | `VOICE` | 22 | `USER2` |
| 7 | `CC/RC` | 15 | `SYNTH1` | 23 | `USER3` |

`CMN:LOOP` (column 4) is a plain value, observed as 0 or 1.

## Kit

**Pad colours: the eleven `CMN:<instrument>` columns (16 to 26).** These hold a colour, not a
level.

| Raw | Label |
|---:|---|
| 0 | `RED` |
| 1 | `ORANGE` |
| 2 | `YELLOW` |
| 4 | `GREEN` |
| 5 | `SKYBLUE` |
| 6 | `LIGHTBLUE` |
| 7 | `BLUE` |
| 8 | `PURPLE` |
| 9 | `MAGENTA` |
| 10 | `PINK` |
| 11 | `WHITE` |

Raw 3 does not occur in any kit. Raw 11 (`WHITE`) is present in all eleven columns, which
**inferred** suggests it is the default.

**Effect types**

| Parameter (column) | Observed values |
|---|---|
| `REV:Type` (27) | 0 `AMBI`, 2 `HALL1`, 3 `HALL2` (raw 1 not seen) |
| `DLY:Type` (34) | 0 `DLY`, 2 `TAPE ECHO` (raw 1 not seen) |
| `DLY:Mode` (45) | 1 `M`, 3 `S+M`, 6 `S+M+L` |
| `MFX:Type` (57) | 0 `COMPRESSOR`, 1 `DRIVE`, 12 `LPF/HPF` |
| `MFX:Sw` (58) | 0 `OFF`, 1 `ON` |
| `LFO:Waveform` (96) | 0 `SIN`, 2 `SAW`, 3 `SQR`, 4 `S&H` (raw 1 not seen) |
| `CTRL:Sel` (99) | 0 `OFF`, 6 `User` |

**Instrument effect type, `INST_FX_01:Type` to `INST_FX_11:Type`.** Union over all eleven
instances:

| Raw | Label |
|---:|---|
| 0 | `COMPRESSOR` |
| 1 | `DRIVE` |
| 2 | `CRUSHER` |
| 3 | `COMP+DRV` |
| 5 | `LPF` |
| 13 | `SATURATOR` |
| 15 | `RING MOD` |
| 16 | `SPREAD` |

Individual instances see subsets of this list. The numbers in between (4, 6 to 12, 14) were not
observed; that does not show they are unused.

**Knob assignments, `CTRL:User1` to `CTRL:User4` (columns 100 to 143).** Union of observed
destinations:

| Raw | Label |
|---:|---|
| 0 | `OFF` |
| 5 | `InstFX` |
| 7 | `Snappy` |
| 8 | `Color` |
| 9 | `Coarse` |
| 11 | `Spread` |
| 18 | `FltCutoff` |
| 22 | `FltEnvDepth` |
| 34 | `Morph` |
| 38 | `FM Freq` |

**Instrument LFO destinations, `INST_01:LFO` to `INST_11:LFO`.**

| Raw | Label |
|---:|---|
| 1 | `Tune` |
| 3 | `Level` |
| 7 | `InstFX` |
| 20 | `FltCutoff` |
| 36 | `Morph` |
| 38 | `FM Depth` |

The knob and LFO lists number destinations separately: `InstFX` is 5 in the first and 7 in the
second. Do not assume a raw value means the same thing in both.

## Pattern

The 128 dumped patterns are uniform in several columns, so only part of each enumeration shows.

| Parameter | Observed |
|---|---|
| `CMN:Scale` | 2 `16th` only |
| `CMN:Inst Scale <instrument>` | 0 `OFF` only |
| `CMN:AutoFillInSw` | 0 `OFF`, 1 `ON` |
| `CMN:AutoFillInSelect` | 0 `A`, 8 `FILL1`, 10 `SCATTER` |
| `CMN:Auto Fill In` | numeric: raw 0 to 4 is 32, 16, 12, 8, 4 |
| `CMN:ScatterType` | raw 0 shown as `1` only |
| `CMN:MOTION SW` | plain 0 or 1 |
| `CMN:Variation` | plain 1, 3 or 15 (a bit mask of variations) |

The dumps show only one scale; the full list is under [Complete lists](#complete-lists).

**Shuffle** is stored offset-binary around 128: raw 128 shows as `0`, 132 as `+4`, 142 as `+14`,
146 as `+18`, 190 as `+62`. Every per-instrument shuffle column in the dump sits at 128.

## Complete lists

The v3.00 image stores the labels of each enumeration in raw order, which fills the gaps above. That
the lists are there is **observed**. Matching each to its parameter is **inferred**: every value seen in
the dumps agrees. Labels are numbered from raw 0.

| Parameter | Labels | Address |
|---|---|---|
| `REV:Type` | 0 `AMBI`, 1 `ROOM`, 2 `HALL1`, 3 `HALL2`, 4 `PLATE`, 5 `MOD`, 6 `HA-DOU` | `0x600D6118` |
| `DLY:Type` | 0 `DLY`, 1 `PAN`, 2 `TAPE ECHO`, 3 `PITCH SHFT` | `0x600D600C` |
| `DLY:Mode` | 0 `S`, 1 `M`, 2 `L`, 3 `S+M`, 4 `S+L`, 5 `M+L`, 6 `S+M+L` | near `0x600D5C44` |
| `LFO:Waveform` | 0 `SIN`, 1 `TRI`, 2 `SAW`, 3 `SQR`, 4 `S&H` | near `0x600D5B00` |
| Instrument effect type | 0 `COMPRESSOR`, 1 `DRIVE`, 2 `CRUSHER`, 3 `COMP+DRV`, 4 `TRANSIENT`, 5 `LPF`, 6 `HPF`, 7 `LPF/HPF`, 8 `L BOOST`, 9 `H BOOST`, 10 `L/H BOOST`, 11 `ISOLATOR`, 12 `THRU`, 13 `SATURATOR`, 14 `FREQ SHIFT`, 15 `RING MOD`, 16 `SPREAD` | near `0x600D57BC` |
| `MFX:Type` | 0 `COMPRESSOR`, 1 `DRIVE`, 2 `OVERDRIVE`, 3 `DISTORTION`, 4 `FUZZ`, 5 `CRUSHER`, 6 `PHASER`, 7 `FLANGER`, 8 `TRANSIENT`, 9 `TRANSIENT2`, 10 `LPF`, 11 `HPF`, 12 `LPF/HPF`, 13 `L BOOST`, 14 `H BOOST`, 15 `L/H BOOST`, 16 `ISOLATOR`, 17 `SBF`, 18 `NOISE`, 19 `FATTENER`, 20 `VINYL SIM` | near `0x600D5CC0` |
| `CMN:Scale` | 0 `8th(T)`, 1 `16th(T)`, 2 `16th`, 3 `32nd` | `0x600D64F4` |
| `CMN:Inst Scale` | 0 `OFF`, 1 `8th(T)`, 2 `16th(T)`, 3 `16th`, 4 `32nd` | `0x600D64F0` |
| `CMN:AutoFillInSelect` | 0 to 7 `A` to `H`, 8 `FILL1`, 9 `FILL2`, 10 `SCATTER` | near `0x600D5F8C` |

## Scaled numbers (not enumerations)

Many raw values are scaled integers whose label carries a unit. They are ordinary mappings, listed
here only so the pattern is clear:

| Parameter | Example |
|---|---|
| `CMN:Tempo` (pattern) | raw 1420 shows as 142.0, tenths of a BPM |
| `CMN:MstrProb` (pattern) | raw 99 shows as `-2%`, 101 as `0%` |
| `PCM:Gain` (tone) | raw 0 shows as `-18dB`, 18 as `0dB`, 19 as `+1dB` |
| `REV:Pre Delay` (kit) | raw 12 shows as `12ms` |
| `REV:LowCut` (kit) | raw 6 shows as `63Hz` |
| `INST_01:Tune` (kit) | raw 128 shows as `0`, 133 as `+5`, 112 as `-16` |

## Duplicate header names

Header names are not unique, which is why position, not name, identifies a column.

| Table | Names that repeat | Columns involved | Example |
|---|---:|---:|---|
| Tone | 1 | 4 | `PCM:TONE_ID` four times |
| Kit | 38 | 147 | `CTRL:User1` eleven times; reserved fields repeat per instrument |
| Pattern | 251 | 4,002 | `VAR_A:INST01 PTN` sixteen times, one per step, for each variation |

The repeated step-word families are the main cause: the header is the same for all 16 steps and
only the position says which step it is.
