---
title: Section engine — descriptor tables, accessor vtables, and writer selection
summary: The section descriptor tables for backup / T8K / T8P, the accessor-and-getter vtable model that reads records of a given stride, and how the writer selects a t8p, t8k, or tsv output.
status: draft
sources:
  - tr8s-team-update/docs/findings-export-path.md
  - tr8s-team-update/tasks/done/T08-dump-engine-in-tcm.md
  - tr8s-team-update/tasks/done/T22-shadow-to-live.md
  - tr8s-team-update/tasks/done/T23-section-loaders.md
  - tr8s/analysis/section_accessors.md
parent: Internals
grand_parent: Analysis
nav_order: 3
---

# The section engine: tables, vtables, and format selection

The backup/export/import machinery is organised around **section descriptor tables** plus a
small **accessor/getter vtable** per data type. This note explains that structure and how the
writer picks an output format. Addresses are from the v3.00 ARM image (base `0x60000000`); they
are evidence, not reproduced code.

## Section descriptor tables

Several parallel descriptor tables describe the sections a file can hold (pattern, kit, tone,
pcm-tone, wave, system, name). Each entry records the section's identity, the bank it binds to,
and its record stride. There are distinct tables for the backup path, the `.t8k` (kit) path, and
the `.t8p` (pattern) path. [observed]

Two table roles seen directly:

- A **live descriptor table** (near `0x6008C2E0`, stride 0x1C per entry) whose `bank` field
  (entry `+0x14`) points at the **live** bank for that section, with the data pointer at
  `+0x10`. The record readers/accessors use this table. [observed, T22]
- A **shadow/backup descriptor** path for the `FACT` container, with its own method table and
  per-section handlers, targeting the shadow buffers. [observed, T22]

The `.t8k` driver reads a small per-section stride table (a handful of rows) to copy the
0x520-byte kit section into the kit bank. [observed, T23]

## The accessor / getter vtable model

Each section type is reached through a small vtable group laid out as
`{accessor, getter, getter2, setter, ...}`. [observed]

- The **accessor** is type-specific. It sets the bank base and the record stride and builds a
  little descriptor `{size, cursor, record_pointer}` for a requested index/count. It is the only
  slot that differs between data types — the pattern accessor uses stride `0x5FB8`, others use
  their own strides. [observed]
- The **getter** is *shared* across every section's group. It reads the descriptor, bounds-checks
  `offset + len <= size`, copies `len` bytes from `record_pointer + cursor`, and advances the
  cursor. It is never called directly — it is reached only virtually, through the table — which
  is why it has no static callers. [observed]
- A second getter returns an export **progress percentage** for the UI (`cursor * 100 / size`),
  unrelated to the byte copy. [observed]
- The **setter** slot for a read-only section (e.g. patterns on export) is a bare return stub —
  patterns are not written back on export. [observed]

The actual byte-move for both read and write is a trampoline into the second (`0x0100xxxx`)
module, which behaves as a plain `memcpy`. [observed] The supporting serialization primitives
(a "region stream" class and the append helpers) live in that module as a support *library*; the
walk-and-emit driver, the registry, the output format, and all file I/O live in the main image.
A literal scan of the second module finds no pointers back to the main-image file API, and its
constructors/append helpers have no in-module callers — it is only ever called *into* from the
main image. [observed, T08]

### The inline accessor family

Independently of the vtable groups, a family of **inline** section accessors occupies a short
code region (around `0x600054F0`). Each computes `index * stride` for one section and returns a
context with a byte offset and a record pointer, the bank base coming from a nearby constant.
This is the C++ `SectionAccessor<Section>::At(index)` idiom inlined per call site. [observed,
section_accessors] A precise detector (a stride `movw` followed shortly by a multiply) finds the
pattern-stride (`0x5FB8`) multiply at exactly three sites; other sections (system `0x2F0`, kit
`0x520`, tone `0x24`, pcm-tone `0x40`) are addressed via the descriptor table's stride field or
by shifts rather than an explicit multiply. [observed] Note that two of these PTN accessor sites
turn out to belong to **display** formatters (a pattern-label builder that prints bank/pattern
numbers, the 16-byte name, and the A–H variation letters from a mask at `pattern + 0x30`), not
to the sequencer engine. [observed, section_accessors]

## How the writer selects t8p vs. t8k vs. tsv

Format selection is entirely in the main image and is driven by which writer function runs and
which descriptor table it consults — not by a runtime format flag inside one universal writer.
[observed]

- **`.t8p` / `.t8k` (binary container):** the container writer (near `0x6000FA76`) carries its
  own extension string island (`t8p`/`*.t8p`/`t8k`/`*.t8k`) and appends whole records from the
  staging bank into the container accumulator. The pattern vs. kit distinction is the section
  table / job vtable it is driven with. [observed]
- **`.tsv` (spreadsheet):** a different writer (near `0x6000F260`) walks fields through the
  parameter catalog and emits text rows; it does no bulk record copy. [observed]
- **Pattern/Kit List `.txt`:** yet another writer (near `0x6000E8BE`) emits a short
  human-readable listing. [observed]

The builder that assembles output filenames holds the full set (`tr8s_ptn.t8p`, `tr8s_kit.t8k`,
and the `tr8s_*.tsv` names), confirming that the three formats are produced by three separate
code paths. [observed]

## Known / inferred / unknown

- **Known:** the descriptor-table + accessor/getter-vtable structure; the shared getter and
  stub setter; the inline accessor family and its confirmed strides; the three-way format split.
- **Inferred:** the inline accessors are template instances; the serialization primitives in the
  second module form a support library (characterised from the boundary, not disassembled).
- **Unknown:** the single top-level loop that enumerates the global region set (vs. a fixed
  call sequence) was not pinned to one address.
