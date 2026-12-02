---
title: Version feature map
summary: "How the application code grew across the nine firmware versions: payload sizes, how consecutive versions were aligned, and what that does and does not tell you about where a feature lives."
status: draft
sources:
  - our cross-version comparison of nine decrypted application payloads (v1.10 to v3.00)
  - payload sizes re-measured from the update files with the update-container tool
parent: Internals
grand_parent: Analysis
nav_order: 10
---

# Version feature map

[Version history](../../concepts/version-history.md) lists what each release changed according to the
release notes, and whether the change landed in preset data or in code. This page is the code-side
companion: how much the application payload changed from one version to the next, how that was
measured, and how far the numbers can be trusted.

## Payload size per version

The payload is the application member of the update container. Sizes are in bytes and are
**observed**: they come from the container header and can be re-read with
`update_container.py info` on your own copy of each update file (see
[Tools and code](../../guides/tools-and-code.md)).

| Version | Payload size | Change from previous | Reading |
|---|---|---|---|
| 1.10 | 2,129,744 | baseline | |
| 1.11 | 2,138,784 | +9,040 | small addition (DJ-sync and preview work) |
| 1.13 | 2,139,600 | +816 | bug-fix scale |
| 2.00 | 2,383,408 | +243,808 | the large feature release; by far the biggest step |
| 2.01 | 2,383,552 | +144 | bug-fix scale |
| 2.03 | 2,387,200 | +3,648 | bug-fix scale |
| 2.50 | 2,465,552 | +78,352 | second feature release |
| 2.51 | 2,465,552 | 0 | same size; a few bytes differ |
| 3.00 | 2,535,360 | +69,808 | third feature release |

The "Reading" column ties each step to the release notes; that pairing is **inferred**, not
something the files state.

## How consecutive versions were compared

The comparison is an alignment, not a byte-by-byte diff. A plain diff breaks as soon as code is
inserted, because everything after the insertion shifts.

1. Take short fixed-size fingerprints of the older payload at regular, closely spaced offsets.
2. Find where each fingerprint occurs in the newer payload.
3. Keep only matches that preserve order (a greedy, monotonic alignment), so a stray repeat of a
   common byte pattern cannot pull the alignment backwards.
4. Stretches between matched anchors are then one of three things: **aligned** (same bytes, maybe
   moved), **changed** (anchors on both sides but different content in between), or **new**
   (present only in the newer payload).

Counting those stretches gives a size of change that is robust to code moving around, which is why
a release can add tens of kilobytes without the whole image looking different.

## What the picture shows

- **Feature releases show as large new regions.** 2.00, 2.50 and 3.00 each add new contiguous
  regions of code or data well beyond the noise floor of a bug-fix, matching the three size jumps
  above. **Observed** for the sizes, **inferred** for the link to specific features.
- **Fix releases are small and local.** 1.13, 2.01 and 2.03 add under four kilobytes each.
- **2.50 to 2.51 is nearly identical.** The payload is the same size and only 16 bytes differ, in
  two separate places. This is the smallest real code change in the set: a patch-sized fix rather
  than a rebuild. **Observed.**
- **New text strings track new features.** Each feature release introduces new user-visible
  strings (new instrument, effect and menu names) in its new regions. We do not list them here;
  they are a weak signal, because compilers and linkers also add incidental strings.

## Limits

- Alignment says where bytes are the same, not what the code does. A new region is a place to
  look, not an explanation.
- Short fingerprints can match in more than one place, and the greedy choice can pick the wrong
  one in repetitive regions such as tables. Treat small "changed" counts as approximate.
- Moved code that was also edited can be reported as new plus removed rather than as one change.
- The comparison covers only the application payload. The panel sub-CPU image and the preset
  file are separate members; see [Open questions](../open-questions.md) for what is still unknown
  about the sub-CPU.
