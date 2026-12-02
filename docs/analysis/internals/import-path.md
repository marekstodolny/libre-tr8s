---
title: Import path — how the firmware reads and validates a backup
summary: The container reader and its validated fields with failure codes, and the critical reconciliation — a .t8p/backup import lands in a shadow ("FACT") container, while the file-to-live-bank path is a separate deserializer family with no shadow-to-live RAM copy.
status: draft
sources:
  - tr8s-team-update/tools/emu/import-path.md
  - tr8s-team-update/tasks/done/T19-import-validation.md
  - tr8s-team-update/tasks/done/T09-how-patterns-reach-the-bank.md
  - tr8s-team-update/tasks/done/T22-shadow-to-live.md
  - tr8s-team-update/tasks/done/T23-section-loaders.md
  - tr8s/analysis/import-validation.md
parent: Internals
grand_parent: Analysis
nav_order: 2
---

# Import path: what the firmware checks before it trusts a file

This note describes how the TR-8S firmware opens, verifies, and ingests a `.t8p`/backup file.
The on-disk byte layout is the sibling note's subject; here we map the *behaviour* — the
container reader, the fields it validates, and the data flow into RAM.

Evidence is from the v3.00 ARM image (base `0x60000000`). "Observed (ran)" means confirmed under
a function-level emulator; "observed (read)" means static disassembly; "inferred" is reasoned.

## The container reader

The container open/verify/walk routine (near `0x6000C7C2`) is shared by the per-family import
front-ends (near `0x60089760` / `0x600899D0` / `0x60089B26`, for pattern / kit / tone — all thin
wrappers around the same reader, differing only by which job-object vtable selects the family).
[observed, T23] Its sequence is:

1. **Open** the file in binary-read mode. [observed]
2. **Header verify** — read a 0x40-byte header, then check: the 4-byte magic equals the
   object's own name string; a header self-CRC field equals CRC-32 over the first 0x3C bytes;
   a reserved word is zero; and the section count is non-zero. [observed]
3. **Entry walk** — for each of `count` sections, read a 0x20-byte entry, verify the entry's
   self-CRC, require its size field to be non-zero, then seek over the section payload.
   [observed]
4. **Entry-array CRC** — verify a header field equals CRC-32 over the whole entry array. This
   depends on every entry's bytes, not on the count alone. [observed, T19 — corrects an earlier
   "function of the count alone" note]
5. **Return success.**

### Validated fields and their failure codes

Every rejection returns a distinct negative error code (the top bit is set, so the caller's
"branch if minus" catches all of them). [observed, T19] In summary:

| field checked | expected relation | failure |
|---|---|---|
| path pointer | non-null | reject |
| header magic `+0x00` | equals object's own name | reject (one code) |
| header self-CRC `+0x3C` | CRC-32 of header[0:0x3C] | reject (same code) |
| header `+0x04` | equals 0 | reject (same code) |
| header `+0x08` (count) | non-zero | reject (same code) |
| entry self-CRC `+0x1C` | CRC-32 of entry[0:0x1C] | reject (distinct code) |
| entry size `+0x08` | non-zero | reject |
| entry-array CRC `+0x38` | CRC-32 of the entry array | reject (distinct code) |
| section data CRC `+0x18` | CRC-32 of the payload (load time) | reject |
| record index | less than entry `+0x10` count | reject |

Two consequences the emulator confirmed by running the reader over crafted inputs:
[observed, ran — import-path.md]

- **Header bytes `0x20..0x2B` are never interpreted.** They lie inside the header self-CRC
  range, so editing them requires re-sealing the `0x3C` CRC — but nothing reads their value. A
  latent getter that would return them exists but has zero callers. An export that leaves them
  zero is accepted. [observed, T19]
- **The section-data CRC `+0x18` is not checked by the container layer** — that layer only
  seeks over payload. Data-content integrity is re-verified later, when a family loader actually
  pulls records into RAM. [observed]

## The critical reconciliation: shadow ("FACT") vs. live — there is no RAM promotion

Earlier framing held that the restore engine traced from the container reader was "the sole
bank ingress." That is **corrected** here. [observed, T22] There are in fact **two parallel
(de)serializers** that both use the same field engine but target different RAM, and they only
ever meet through a file round-trip — never a shadow-to-live RAM copy.

### 1. The shadow container ("FACT")

A `.t8p`/backup import drives a container tagged `FACT`, whose section handlers deserialize file
records into a *shadow* set of buffers (one section-size above each live bank). The decoded
record first lands in the single resident staging slot (`0x6083E7F4`), is snapshotted, its
header is validated (a type byte and a count are range-checked), and on success it is memcpy'd
into the shadow buffer at `shadow_base + index * stride` — e.g. kit records (`0x520` bytes),
tone records (`0x24`), pcm-tone records (`0x40`). [observed, T09/T22] Crucially, these same
shadow buffers are also the **source** when the firmware serializes a file back out: shadow and
file are a self-contained round-trip image. [observed, T22]

### 2. The live-bank deserializer (a separate family)

The data that actually becomes the live sound reaches the live banks through a **different**
loader family, dispatched by file type, that builds a file stream and deserializes **straight
into the live banks** — pattern bank (`0x60429D60`, region `0x2FDC00`), kit bank (`0x603E69B4`,
`0x29000`), tone bank (`0x60410914`, `0x9000`), pcm-tone bank (`0x60419AA0`, `0x10000`).
[observed, T22] The live descriptor table's `bank` field is the only reader-visible pointer,
and it always points at live.

### Bounded proof that no shadow-to-live copy exists

The absence of a RAM promotion step was established by exhaustive search, not by failing to
find one casually: [observed, T22]

- All 84 call sites of the two memcpy trampolines were decoded; none copies a shadow base to a
  live base (no site loads both a shadow and a live base together).
- Every literal reference to the three shadow bases and the live/PTN bases was classified: each
  shadow reference is an import-destination or serialize-source; each live memcpy reference is
  the direct file-to-live loader.
- The double-buffer/commit and pointer-swap hypotheses were both checked and found to have zero
  candidate sites.

**Conclusion.** The shadow ("FACT") buffers are a file-image working copy; the live banks are
written only by the direct file-to-live loader. This also explains the export-side experiment
(see the export note): writing into the staging/shadow buffers cannot change the live sound,
because nothing copies shadow to live in RAM. [observed, T22]

## Cold start and factory defaults

On a cold start with nothing to restore, the banks are simply the zeroed BSS left by the
scatter-load memset; a zeroed pattern record decodes to a blank pattern. [observed, T09] No
code in this image synthesises a factory pattern set into RAM — any non-empty factory content
is ordinary backup data living outside the executable image and reaches the banks through the
same loader path as a user backup. [observed/inferred, T09]

## Round-trip closure (emulator)

A function-level emulator closes the loop: the emulator's own produced `.t8p` files are read
back by the firmware's own loaders under emulation, and the loaded section bytes match what was
written, byte for byte (verified for the pattern record loader and the kit step driver; an
out-of-range index is cleanly rejected). [observed, ran — T23]

## Known / inferred / unknown

- **Known:** the container reader's field checks and failure codes; that header `0x20..0x2B`
  and the container-layer data CRC are not gating; the two-container (shadow vs live) topology
  and the bounded proof of no RAM promotion; round-trip closure under emulation.
- **Inferred:** factory content is external backup data, not firmware-resident.
- **Unknown:** the boot-time caller that invokes the restore engine at power-on (reached through
  an object vtable); per-family record *schema* acceptance beyond the CRC layer.
