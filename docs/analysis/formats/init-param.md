---
title: The init / parameter file
summary: Layout of the factory preset-data container (init_param) — an INIT wrapper around three redundant LZSS streams, each a TR8S section container with fully recomputable CRC-32 checksums.
status: draft
sources:
  - clean-room analysis of the factory preset container across nine update versions (v1.10 → v3.00)
  - cross-checked against a clean LZSS round-trip reimplementation and per-version CRC verification
parent: Formats
grand_parent: Analysis
nav_order: 7
---

# The init / parameter file

The TR-8S carries its factory preset data — the default patterns, kits, tones and system
settings — in a single preset-data file (the `init_param` container) that ships inside each
firmware update. Despite living next to encrypted application code, **this file is itself
plaintext**: there is no key involved, the compression is a textbook algorithm, and every
checksum in it is a standard CRC-32 you can recompute. This note describes its layout as a
clean-room format spec.

The structure has three nested layers:

1. an outer **`INIT`** wrapper with a 48-byte header;
2. **three byte-identical compressed copies** (triple redundancy) of one dataset, each an
   Okumura-style LZSS stream;
3. the decompressed payload, which is a **`TR8S` section container** holding five sections (unlike a
   [backup](backup-container.md), it has no `SMPL` block).

All multi-byte integers are little-endian. All checksums are the standard reflected CRC-32
(the zlib/PKZIP polynomial and convention).

## Layer 1 — the `INIT` wrapper

### Header (48 bytes at offset 0)

| offset | size | field | notes |
|---|---|---|---|
| `0x00` | 4 | magic | ASCII `INIT` |
| `0x04` | 4 | file size | total file length |
| `0x08` | 4 | compressed size [0] | byte length of one compressed stream |
| `0x0C` | 4 | compressed size [1] | same value, repeated |
| `0x10` | 4 | compressed size [2] | same value, repeated |
| `0x14` | 4 | uncompressed size [0] | decompressed length; constant across all versions |
| `0x18` | 4 | uncompressed size [1] | same value, repeated |
| `0x1C` | 4 | uncompressed size [2] | same value, repeated |
| `0x20` | 16 | reserved | zero in every version observed |

The compressed and uncompressed sizes are each stored three times, once per redundant copy,
so each of the three streams is independently self-describing and locatable. The header
itself carries no checksum; integrity is covered by the trailer (below) and by the per-section
checksums inside the payload.

### Body

Immediately after the header come the three compressed streams back to back, then zero
padding, then a 48-byte trailer. The streams begin at `0x30 + k * (compressed size)` for
`k = 0, 1, 2`.

```
0x000030  stream A  (LZSS)   ─┐
          stream B  (LZSS)    ├─ byte-for-byte identical
          stream C  (LZSS)   ─┘
          zero padding
(end-0x30) trailer (48 bytes)
(end)     EOF
```

The three copies are byte-for-byte identical — a classic flash-integrity / recovery pattern,
where the device can CRC-check each copy and fall back to a good one.

### Trailer

The trailer is a mirror of the header placed at `file size - 0x30`, **except its final four
bytes**, which hold `CRC32` of every byte before it. The device enforces this value: a rebuild
that leaves it zeroed is rejected at update time. (The header's own last four bytes are zero;
only the trailer copy carries the file CRC.)

## Layer 2 — the LZSS codec

Each stream is a textbook **Okumura LZSS** with these parameters:

- a 4096-byte ring buffer, zero-prefilled, with the write pointer starting at `0xFEE`;
- a flag byte whose bits are consumed least-significant-first: a `1` bit means "copy one
  literal byte", a `0` bit means "back-reference";
- a back-reference is two bytes `lo, hi`, decoded as a 12-bit ring offset and a length:

```
offset = lo | ((hi & 0xF0) << 4)     # 12-bit absolute ring offset
length = (hi & 0x0F) + 3             # 3..18 bytes
```

Decoding one stream consumes exactly its compressed size and emits exactly the uncompressed
size. A clean reimplementation round-trips all nine firmware versions.

## Layer 3 — the decompressed `TR8S` container

Each decompressed stream is a section container with the same shape as the device's export
files (see [the .t8p container](t8p-container.md) and [the section engine](../internals/section-engine.md)):
a top header, then a run of section headers each followed by that section's records.

### Top header (64 bytes)

| offset | size | field | notes |
|---|---|---|---|
| `0x00` | 4 | magic | ASCII `TR8S` |
| `0x04` | 4 | reserved | `0` |
| `0x08` | 4 | section count | `5` |
| `0x0C` | 4 | reserved | `0` |
| `0x10` | 16 | name | space-padded; blank in factory data |
| `0x20` | 12 | unit id | unique ID of the panel chip in the unit that wrote the data (see below) |
| `0x2C` | 12 | reserved | `0` |
| `0x38` | 4 | header checksum 1 | `CRC32` over the five concatenated section headers |
| `0x3C` | 4 | header checksum 2 | `CRC32` over the top header's first `0x3C` bytes |

The value at `0x38` turns out to be **constant across all versions** even though the section
contents change. That is a property of the CRC-32 "append residue" identity: each section
header ends with a CRC of itself, which makes the CRC over the run of section headers
invariant. It is not a sign that nothing changed.

### Section table

The five sections are laid out contiguously and exactly fill the decompressed image, at fixed
offsets in every version (a pre-allocated layout; later firmware simply fills more of it):

| tag | count | stride | contents |
|---|---|---|---|
| `SYS ` | 1 | `0x2F0` | one global/system-settings record |
| `PTN ` | 128 | `0x5FB8` | 128 pattern records (the bulk of the file) |
| `KIT ` | 128 | `0x520` | 128 kit records |
| `TONE` | 1024 | `0x24` | the fixed PCM instrument catalog |
| `PCMT` | 1024 | `0x40` | PCM-tone slots — all zero (reserved) in every version |

### Section header (32 bytes)

| offset | size | field |
|---|---|---|
| `+0x00` | 4 | tag (4 ASCII bytes) |
| `+0x04` | 4 | reserved |
| `+0x08` | 4 | data size (`= count * stride`) |
| `+0x0C` | 4 | reserved |
| `+0x10` | 4 | count |
| `+0x14` | 4 | stride (record size) |
| `+0x18` | 4 | checksum 1 — `CRC32` of the section data |
| `+0x1C` | 4 | checksum 2 — `CRC32` of the header's first `0x1C` bytes |

### Record and name encoding

Each record begins with a 16-byte name field in plain ASCII, space-padded, read forward —
there is no byte reversal or stride trick. (Names can look interleaved if you run a string
dump over the *compressed* stream, because LZSS framing chops the literal runs; in the
decompressed data they are clean.) Unused slots read as spaces or a dash fill.

- **TONE** records are 36 bytes: a name plus parameters, the first parameter byte being an
  instrument category (bass, snare, tom, and so on). This is the device's fixed PCM
  instrument catalog.
- **KIT** records are 1312 bytes: a name, kit parameters, and a per-pad array selecting which
  TONE each pad plays.
- **PTN** records are 24,504 bytes: a name, pattern metadata, and per-track / per-step arrays.
- **SYS** is a single 752-byte global-settings record.
- **PCMT** slots are 64 bytes and are entirely zero in every version — a reserved table,
  likely populated at runtime rather than from this file.

## Checksums are fully recomputable

Every checksum in the file is a standard CRC-32 and can be regenerated from the data it
covers. To re-seal an edited section:

1. edit the record data;
2. write the section's data CRC at `+0x18`, then its header CRC at `+0x1C`;
3. write the top header's `0x38` (CRC over the five section headers) and `0x3C` (CRC over the
   first `0x3C` bytes);
4. LZSS-recompress and write the three identical copies at `0x30 + k * (compressed size)`;
5. update the `INIT` compressed sizes and file size, and copy the header into the trailer
   slot with the trailing file CRC filled in.

A naive all-literal re-encode will not fit the file's size budget, so a real greedy LZSS
encoder is needed; edited preset data stays highly compressible, so there is ample headroom.

## Known / inferred / unknown

- **Known.** The `INIT` wrapper and triple-redundancy layout; the LZSS parameters (round-trip
  verified on all versions); the `TR8S` container, its five sections, and the CRC-32 scheme
  (every stored checksum matches a recomputation).
- **Inferred.** The three redundant copies exist for flash integrity / recovery; `PCMT` is a
  forward-compatibility reserve filled at runtime.
- **Unit id.** The 12 bytes at top-header `0x20` are not a checksum of the sections. In exports and
  backups the same field is the panel chip's unique ID (see
  [t8p-container.md](t8p-container.md)). The factory values have the form of an STM32 unique ID too,
  so they are **inferred** to come from the unit on which the factory data was saved.
- **Unknown.** Whether the updater checks the value.

## Cross-version note

The preset file is byte-identical within some release groups, which tells you where a feature
was *code* rather than *data*. For example, the whole file is unchanged across the v2.00–v2.51
group, so the features those releases advertised (see [version history](../../concepts/version-history.md))
added engine code, not factory presets. The TONE catalog in particular never changes across
any version — so the new modelled instruments introduced in later firmware live in the
application code and wave data, not here.
