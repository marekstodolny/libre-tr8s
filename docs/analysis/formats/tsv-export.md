---
title: The .tsv pattern table export
summary: The device's human-readable tab-separated pattern export — its ~4117-column geometry and how each column maps back to a (block, track, step) in the pattern record.
status: draft
sources:
  - clean-room analysis of the pattern .tsv writer and a real device .tsv sample
  - cross-checked against the verified PTN record layout
parent: Formats
grand_parent: Analysis
nav_order: 5
---

# The `.tsv` pattern table export

Alongside the binary export, the TR-8S can write a **human-readable tab-separated table** of its
patterns. Each row is one pattern; each column is one parameter or one step cell. Because the
columns are a flat, ordered projection of the pattern record, the `.tsv` is an independent,
text-form witness of the [pattern record layout](pattern-record.md) — and it was used to verify
that layout cell-for-cell.

## File shape

- Line 1 is the header row (column names); each following line is one pattern. A full dump is the
  header plus 128 pattern rows.
- A pattern row has **4117 columns**, laid out as:

```
4117 = 2  (metadata)
     + 95 (CMN: common parameters)
     + 10 * 402  (one block per variation: VAR_A..VAR_H, FILL1, FILL2)
```

The two leading metadata columns are the pattern number and the pattern name; they are not record
bytes. The 95 `CMN:` columns are the pattern-common parameters.

## One variation block = 402 columns

Each of the ten blocks contributes 402 columns, in this order:

| columns | count | meaning |
|---|---|---|
| Accent | 1 | the `u16` accent mask |
| Accent Weak | 1 | the `u16` accent-weak mask |
| 12 PTN tracks × 16 steps | 192 | `INST01`..`INST11` then `TRIG`, 16 step words each |
| 13 PRM tracks × 16 steps | 208 | `INST01`..`INST11` then `OTH0`, `OTH1`, 16 words each |

`1 + 1 + 192 + 208 = 402`. This is the header-side proof of the record's block layout: the 12
PTN tracks and 13 PRM tracks, 16 steps each, matched by the binary record's `0x94`/`0x394` arrays.

Column names come from the firmware's parameter-name catalog (the same names used elsewhere, e.g.
`INST01 PTN`, `OTH0 PRM`, `Accent Weak`). The section prefixes (`CMN:`, `VAR_A:`..`VAR_H:`,
`FILL1:`, `FILL2:`) are prepended by the writer at runtime — they are not stored strings.

## Column → (block, track, step) / record offset

Let the block index be `k = 0..9` (`VAR_A..VAR_H, FILL1, FILL2`) with `block_base = k * 0x984`
inside the pattern record. Then for a column:

```
col 0, 1                     -> pattern number, pattern name   (metadata; not record bytes)
cols 2..96    (95)  CMN      -> pattern-common parameters
cols 97..     block k, local index j (0..401):
    j == 0                   -> Accent        u16 @ block_base + 0x90
    j == 1                   -> Accent Weak   u16 @ block_base + 0x92
    2   <= j < 194  (PTN)    -> t = (j-2)//16   (0..11),  s = (j-2)%16
                                u32 @ block_base + 0x94  + t*0x40 + 4*s
    194 <= j < 402  (PRM)    -> t = (j-194)//16 (0..12),  s = (j-194)%16
                                u32 @ block_base + 0x394 + t*0x40 + 4*s
```

This reproduces the verified record layout exactly (accent at `+0x90`/`+0x92`, PTN table at
`+0x94`, PRM table at `+0x394`, one `u32` per step at `track*0x40 + 4*step`). See
[pattern-record.md](pattern-record.md) for the step-word decode.

## Cell value formatting

Cells are formatted in a `display (raw)` style, so the table is readable but still carries the
exact stored value:

- **Scalars with an enum/scale** print the display token and the raw value in parentheses, e.g.
  `Tempo = "142.0 (1420)"`, `Scale = "16th (2)"`, `Shuffle = "0 (128)"`.
- **Plain scalars with no enum** print a single value, e.g. `Variation = "3"`,
  `Accent = "4369"` (decimal of `0x1111`).
- **Step words** bypass the enum formatter and print as raw 32-bit hex, e.g.
  `VAR_A:INST01 PTN = "0x00000050"`, `VAR_A:OTH0 PRM = "0x00000000"`. To decode these, apply the
  PTN step bitfield (for the PTN tracks) from [pattern-record.md](pattern-record.md); PRM words are
  raw motion/parameter values.

## Note: this is not the "Pattern/Kit List" `.txt`

The TR-8S also writes a separate, prose-style `Pattern/Kit List` text file (with lines like
`<n>-<nn> = "<name>" ;` and a per-pattern `… Kit … Tempo …` summary). That list file is a
different exporter from this tabular `.tsv`. An earlier note conflated the two on the strength of a
nearby `tsv`/`*.tsv` string; the 4117-column pattern table described here is the real `.tsv`, and
the list `.txt` is its own thing.
