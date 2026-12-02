---
title: Export path — how the firmware writes a .t8p / backup
summary: The staging bank, the container accumulator, the per-section writer, and the hardware-assisted CRCs that seal a backup file; and why the real .tsv writer is a different function from the Pattern/Kit List .txt writer.
status: draft
sources:
  - tr8s-team-update/docs/findings-export-path.md
  - tr8s-team-update/tasks/done/T01-staging-buffer-fill.md
  - tr8s-team-update/tasks/done/T05-thunk-interfaces.md
  - tr8s-team-update/tasks/done/T08-dump-engine-in-tcm.md
  - tr8s-team-update/tasks/blocked/T20-real-writer-end-to-end.md
  - tr8s/analysis/section_accessors.md
parent: Internals
grand_parent: Analysis
nav_order: 1
---

# Export path: how the firmware produces a backup file

This note describes, in our own words, how the TR-8S firmware turns its live pattern/kit
data into an on-disk `.t8p` (pattern) or `.t8k` (kit) backup container. It is a behavioural
map of the subsystems involved; the companion sibling note covers the on-disk byte layout.

All observations come from static analysis of the v3.00 ARM image (Thumb/ARMv7-M, SDRAM load
base `0x60000000`). "Observed" means read directly from disassembly; "inferred" means reasoned
from surrounding evidence. Nothing was executed on hardware for this note; where a function-level
emulator was used, it is called out.

## The three buffers that matter

The export pipeline moves bytes between three distinct RAM regions. Keeping them separate is
the key to understanding the path:

- **A resident staging bank** (around `0x6083E7F4`). This is *not* a scratch buffer filled
  just before each write — it is a long-lived, record-indexed bank that holds the current
  pattern/file content. The writers read records straight out of it at
  `base + index * record_size`. [observed, T01] An experiment that changed the literal feeding
  the *other* (accessor) bank pointer had no effect on the produced file, which confirms the
  writers read this resident bank, not the accessor path. [observed, T01]

- **A container accumulator** (around `0x6074AF2C`). This is the growing output object for the
  `.t8p`/`.t8k` file. The section table names it as the output buffer, and both the direct
  bank serializers and the per-section writer append into it. [observed]

- **A separate list working-copy** (around `0x6072A974`) used only by the human-readable
  Pattern/Kit **List** `.txt` exporter — not by the real `.tsv` writer. [observed]

## Step 1 — section accessors build a small descriptor

A family of tiny inline "section accessor" blocks each computes `index * stride` for one
section type and fills a small context record with a byte offset and a record pointer.
Confirmed strides include the pattern record size (`0x5FB8` bytes) and a system record size
(`0x2F0`). [observed, section_accessors] These accessors are the C++-template-style
`SectionAccessor<Section>::At(index)` idiom inlined at each call site, which is why the stride
constants appear scattered through the image rather than in one table. [inferred]

A matching getter consumes that descriptor: it bounds-checks `offset + len <= size`, reads the
source pointer from the descriptor, copies `len` bytes, then advances the cursor. [observed]
The byte-copy itself is a small trampoline into a second address region (`0x0100xxxx`, the
on-chip RTOS/TCM module) that behaves as a plain `memcpy(dest, src, len)` with no alignment or
size constraint. [observed, T05]

## Step 2 — the per-section writer appends records

The `.t8p` writer (near `0x6000FA76`) is identified by its own embedded filename/extension
string island (`t8p`, `*.t8p`, `t8k`, `*.t8k`). [observed] For each selected pattern it:

1. reads the pattern number from the caller's index list,
2. multiplies it by the record stride to form the source offset,
3. appends that record from the staging bank into the container accumulator via the
   append helper. [observed, T01]

The append helper dereferences the destination container object (it reads the container's
growable buffer field) and forwards `source_base + offset`, a byte length, and a small flag.
[observed, T05] Before the writer runs, a reset helper clears the accumulator's header fields;
it does **not** refill the staging bank. [observed, T01]

## Step 3 — CRCs are sealed through a hardware block

The container format carries several CRC-32 fields (a header self-CRC, a per-entry self-CRC,
an entry-array CRC, and a per-section data CRC). On the write side these are computed with the
help of a hardware CRC/accumulator peripheral at `0x40105000`: helper routines take a
semaphore, trigger the block, feed the FIFO, and read back a status/result word that is
compared against an expected value. [observed, T08] The control/reset register in that block
is at `0x40105084`; a function-level emulator models it as an ordinary register stub.
[observed, T20]

## The container vs. the text exporters — three distinct writers

A recurring confusion worth stating plainly: the firmware has **three** different "export"
writers, and they are not the same function. [observed, findings-export-path]

- **The `.t8p`/`.t8k` container writer** (near `0x6000FA76`) — bulk-appends whole `0x5FB8`
  pattern records into the binary container. This is the backup path.
- **The real `.tsv` writer** (near `0x6000F260`) — emits one spreadsheet-style row per step
  (thousands of columns per pattern), reading each field through the parameter catalog. It does
  **no** bulk record copy, so it is *not* one of the fourteen `0x5FB8` copy sites. [observed, T04]
- **The Pattern/Kit List `.txt` writer** (near `0x6000E8BE`) — a short human-readable listing
  (kit/tempo/variation summary per pattern). An earlier draft mistook this for the `.tsv`
  writer because a `tsv` string sits nearby in shared file-dialog code; that attribution is
  corrected — the nearby string is not this writer's. [observed, findings-export-path]

Filenames in the builder confirm the split: the firmware produces `tr8s_ptn.t8p`,
`tr8s_kit.t8k`, and separate `tr8s_*.tsv` files. [observed]

## Running the writer end-to-end — partially blocked

A function-level emulator can reproduce the writer's call sequence by hand and produce a
byte-accurate container. Getting the firmware's *own* top-level per-section driver (near
`0x60011CD6`) to run the whole six-section export by itself is **blocked**: that driver queries
a µT-Kernel-managed "pattern store" subsystem (rooted at a device singleton the boot code
builds) for each pattern's real size and content, and that subsystem is not present unless boot
initialisation runs. [observed, T20] The emulator therefore hand-supplies the pattern
sizes/content; a fully self-driven, byte-for-byte end-to-end run awaits modelling that store.
[blocked, T20]

## Known / inferred / unknown

- **Known:** the three-buffer topology; the accessor/getter/append mechanism; the `.t8p`
  writer's identity and its `0x5FB8` record append; the hardware CRC block; the three-way split
  between container, `.tsv`, and List `.txt` writers.
- **Inferred:** the accessors are inlined template instances; the `memcpy`/append bodies live
  in the second (`0x0100xxxx`) module and were characterised only from their call sites.
- **Unknown / blocked:** a self-driven end-to-end writer run (the pattern-store subsystem is
  built by boot init a function-level harness does not run).
