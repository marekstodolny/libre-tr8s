---
title: The pattern (PTN) record
summary: The 0x5FB8-byte pattern record — ten variation blocks, the per-step track tables, and the step-word bitfield.
status: draft
sources:
  - clean-room analysis of factory pattern banks and real device exports
  - cross-checked against the device .tsv table export (step-for-step)
  - Roland's MIDI Implementation Chart and Reference Manual (ALT notes, Flam Spacing range)
parent: Formats
grand_parent: Analysis
nav_order: 3
---

# The pattern (`PTN`) record

A pattern record is `0x5FB8` (24,504) bytes. It is the item stored in the `PTN ` section of a
`.t8p` export ([t8p-container.md](t8p-container.md)) and in the backup, and it is the same format
used internally. The decode below was verified cell-for-cell against the device's own `.tsv`
export ([tsv-export.md](tsv-export.md)): every populated step word in a 23-pattern export matched.

All integers are little-endian.

## Top-level structure

```
0x0000 + k*0x984   variation block k, k = 0..9
0x5F28 .. 0x5FB8   0x90-byte trailer (zero in every record observed)
```

The ten blocks are the pattern's variations, in this fixed order:

| k | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|---|
| variation | A | B | C | D | E | F | G | H | FILL1 | FILL2 |

`10 * 0x984 + 0x90 = 0x5FB8`. The `0x90` trailer after the last block is zero in all samples.

## Record header (block 0)

Block 0 additionally carries the record header. These fields live at the start of the record and
are **not** repeated in blocks 1..9 (whose corresponding bytes are zero):

| offset | size | field | notes |
|---|---|---|---|
| `0x00` | 16 | name | space-padded ASCII |
| `0x10` | 2 | tempo | BPM × 10 (e.g. `0x058C` = 1420 = 142.0 BPM) |
| `0x12` | 1 | kit number | the linked kit: 1-based index into the kit bank |
| `0x13` | 1 | (unresolved) | a small per-pattern field, values ~0..3; purpose unconfirmed |
| `0x30` | 1 | A–H variation mask | bit 0 = A … bit 7 = H |
| `0x70` | 1 | motion flag | `0` / `1` |
| `0x72` | 1 | kit link | `1` = load the kit at `+0x12` with the pattern, `0` = don't |

### The variation mask is a UI/exposure mask, not a storage map

The A–H mask at `+0x30` records which variations the UI exposes, matching the `AB------`-style
column in the device's companion text listing (bit 0 → `A`). It does **not** tell you which blocks
contain data: blocks whose mask bit is clear can still hold instrument data, and masked-on blocks
that look unused may simply be copies of another block. Always parse all ten blocks.

## A variation block (`0x984` bytes)

Offsets below are **block-relative** (add `k*0x984`). The step data is **dense and positional**:
each track is a flat array of 16 `u32` step words, one per step, and the instrument is implied by
the track index — there is no instrument id, step number or channel stored in a word.

| offset | size | field |
|---|---|---|
| `+0x90` | 2 | accent mask (bit `s` = step `s` accented) |
| `+0x92` | 2 | accent-weak mask |
| `+0x94` | 12 × 16 × 4 | **PTN tracks** — track `t` step `s` at `+0x94 + t*0x40 + 4*s` |
| `+0x394` | 13 × 16 × 4 | **PRM tracks** (motion/parameter) — track `t` step `s` at `+0x394 + t*0x40 + 4*s` |
| `+0x6D4` .. `+0x984` | — | zero |

Track order within each table:

- **PTN tables (12 tracks):** `0..10` = `INST01`..`INST11`, `11` = `TRIG`.
- **PRM tables (13 tracks):** `0..10` = `INST01`..`INST11`, `11` = `OTH0`, `12` = `OTH1`.

The PTN region is `12 * 0x40 = 0x300` bytes, so it ends exactly where the PRM region begins
(`+0x94 + 0x300 = +0x394`); the PRM region is `13 * 0x40 = 0x340` bytes.

## The PTN step word

Each PTN step is one `u32`. `0x00000000` means **no step** (the step is off); any non-zero word is
a step that is on, with its options packed as:

![The 32 bits of a step word, from bit 31 on the left to bit 0 on the right, with each field labelled](../../assets/img/step-word.svg)

*Example: a step at velocity 100 with the ALT sound, three sub-steps, a 70 % chance of playing and,
when it plays, an 80 % chance of playing the sub-steps. Both chances are stored as the chance of
**not** playing, in tenths. The word is made up for illustration, not taken from a pattern.*

| bits | field | range | meaning |
|---|---|---|---|
| 0–7 | velocity | 1–127 | step on at this velocity; `0` in bits 0–7 ⇒ no step. `0x50` (80) is the default |
| 8–10 | sub-step | 0–4 | `0` = unset, `1` = flam, `2` = 1/2, `3` = 1/3, `4` = 1/4 |
| 11–14 | reserved | 0 | always zero in observed data; the firmware reads bit 11 as part of the sub-step (`0x60055516`), so keep it clear |
| 15 | ALT | 0/1 | play the instrument's alternate sound (ALT INST) |
| 16–19 | probability | 0–10 | chance of **not** playing, in 10 % steps: raw `n` plays `(10 − n) × 10` % of the time (`0` = unset, always plays) |
| 20–23 | sub-probability | 0–9 | same encoding, for the sub-step; only meaningful when a sub-step is set |
| 24–31 | reserved | 0 | always zero |

So `0x00000050` is the ordinary "step on, velocity 80, no options" word — not an empty cell. The
empty cell is `0x00000000`. A fresh/empty variation leaves instrument tracks at `0x00000000` while
the `TRIG` track keeps its all-`0x50` default.

### What the options do

Addresses are for v3.00. ALT, flam, sub-step 1/2 and the inverted probability are confirmed on a v3.00
unit, by setting each on one step and reading its word from RAM. The rest is read from the firmware.

- **ALT** (bit 15) chooses between two notes for each instrument (`0x60055516`, selector
  `0x6004FD0C`, table `0x600B8314`). The pairs match the *Note Number* and *Note Number (ALT)*
  columns of Roland's MIDI Implementation Chart, for example BD 36/35, SD 38/40 and HC 39/54.
- **Flam** (sub-step `1`) adds one extra hit after a delay chosen by the Flam Spacing setting. The
  delay table (`0x600B8968`) has nine entries, matching the `0–8` range in the Reference Manual. At
  setting `0` there is no extra hit; `1` to `8` are 20 to 48 ms, in steps of 4 ms.
- **Sub-steps** `2`, `3` and `4` divide the step's length by that number and play that many hits.
- **Probability** (`0x6005549C`) is stored as the chance of *not* playing, so raw `3` plays 70 % of
  the time. The chance of playing is compared with a pseudo-random number (`0x60000620`). Master
  Probability is added first, except on steps already at 100 %; the manual likewise says it has no
  effect where no probability is set.
- **Sub-probability** works the same way. If it fails, the step still plays once, without the flam
  or sub-step.

### Evidence and caveats (read before implementing)

- **Velocity**, **sub-step** (bits 8–10 only), and **probability** are exercised in the sample
  exports, and their bit positions are verified against the `.tsv`. Probability values are exactly
  `0..10`. The `.tsv` prints step words as raw hex, so it does not show what the values mean.
- **ALT** (bit 15), **sub-probability** (bits 20–23) and the **accent-weak mask** are **zero
  throughout the available sample set.** ALT has since been seen on a unit. The accent-weak
  position rests on the firmware's UI strings and the factory parameter set, not on a witnessed
  non-zero value in these samples. Treat it and sub-probability as well-founded but not sample-proven.
- *Correction:* earlier versions of this page called bit 15 flam, read sub-step `1` as 1/1, and
  described probability without saying that the stored value is inverted.
- *Still to confirm on a unit:* sub-probability. Set it on one step with a sub-step, and read the word.
- This bitfield **applies to PTN step tracks only.** The PRM/motion words are a different encoding
  (they use high bytes such as `0x80xxxxxx` / `0x40xxxxxx` as flags/parameter data) and must **not**
  be decoded with the step bitfield above. Their internal layout is not fully resolved here.

## Accent masks

The accent mask at `+0x90` is a 16-bit per-step bitmask, verified against the `.tsv` (for example
a mask of `0x1111` appears as decimal `4369` in the table). The accent-weak mask at `+0x92` is
placed by adjacency and the track/column layout; it is zero in all available samples, so its exact
offset is inferred rather than independently proven.

## Reading one pattern (summary)

1. For each block `k = 0..9`, set `base = k * 0x984`.
2. Read the accent masks at `base+0x90` / `base+0x92`.
3. For PTN track `t` (0..11) and step `s` (0..15), read the `u32` at `base + 0x94 + t*0x40 + 4*s`
   and decode with the step-word table above.
4. For PRM track `t` (0..12), read the `u32` at `base + 0x394 + t*0x40 + 4*s` as a raw
   motion/parameter value (do not apply the step bitfield).
5. The record header (name, tempo, kit, variation mask, motion flag) lives only in block 0.
