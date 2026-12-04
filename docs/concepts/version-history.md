---
title: Version history
summary: A factual, reworded changelog of what changed across TR-8S system versions — features, fixes and behaviour changes — alongside where our own structural analysis places each change (preset data vs. engine code).
status: draft
sources:
  - our cross-version structural analysis of nine decrypted application payloads (v1.10 → v3.00)
  - factual changes cross-checked (and restated in our own words) against the manufacturer's published update histories
parent: Concepts
nav_order: 8
---

# Version history

This page is a distilled, factual record of what changed between TR-8S system versions, kept
as analysis context rather than as an update guide. The feature and fix facts are stated in
our own words; they are cross-checked against the manufacturer's published update histories
but not copied from them. Where our own work adds something, it is called out: for each
release we note whether the change showed up as **preset data** (in the factory
[init / parameter file](../analysis/formats/init-param.md)) or as **engine code** (in the
application image), because the two live in different places and matter differently for
modification.

We have examined nine decrypted application payloads, v1.10 through v3.00. A few earlier
point releases (v1.02–v1.05) exist in the published histories but are outside the set we
analysed; their highlights are summarised at the end.

## Per-version summary

| Version | Date | What changed (reworded) | Where our analysis places it |
|---|---|---|---|
| 1.10 | Aug 2018 | Added a step-loop feature and an audible preview when importing user samples. Fixed a bug where importing a pattern together with a kit could error or load the wrong pattern. | Baseline of our analysed set. |
| 1.11 | Dec 2018 | Sound preview now also plays out over USB. Added support for syncing playback with a popular DJ application over USB (requires a compatible DJ controller). | Engine code only — the preset file is byte-identical to v1.10. |
| 1.13 | Sep 2019 | Fixed a bug where an imported user sample could come back silent. | Small engine change; minor preset-data edit. |
| 2.00 | Aug 2020 | Large feature release: added an FM tone generator, new preset patterns and kits, a reload function, several new instrument-effect types, a reverb send on the delay, and a control shortcut. New kits/patterns require a factory reset after updating to load them. | Both: new engine code *and* a substantial preset-data refresh (most preset patterns reworked; kit slots added, including the FM kits). |
| 2.01 | Jan 2021 | Fixed a bug where MIDI could lose sync when the pattern was changed. | Engine code only — preset file unchanged from v2.00. |
| 2.03 | Sep 2021 | Fixed a bug where switching variation during playback could briefly sound the wrong variation. | Engine code only — preset file unchanged from v2.00. |
| 2.50 | Aug 2022 | Added tone-shaping FM-model instruments; new reverb, delay and master-effect types; probability and master-probability functions; random-instrument functions; and a step-repeat option during the step loop. | Engine code only — the preset file is still byte-identical to the v2.00 group. |
| 2.51 | Oct 2022 | Fixed a freeze that could occur on certain operations. | A tiny engine change (only a handful of bytes differ); preset file unchanged. |
| 3.00 | Sep 2023 | Added a set of CR-78 modelled instruments and a pitch-controllable chromatic 808 bass instrument; added a kit-reload function; companion-editor and low-resolution "compact mode" support. | Both: new engine/model code, and preset-data edits (new CR-78 themed kits and a full pattern-name refresh). The new *modelled instruments themselves* are code and wave data, not preset records. |

## What the structural view adds

Two facts fall out of comparing the preset file across versions that the published histories
do not state directly:

- **The factory preset file is unchanged across whole release groups.** It is byte-identical
  across v1.10–v1.11 and across the entire v2.00–v2.51 group. So the headline features of, for
  example, v2.50 (FM-model instruments, probability, new effects) were delivered as engine
  code, not as new factory data. This is useful when deciding where a feature can be touched.
- **The fixed instrument catalog never changes.** The TONE catalog in the preset file is
  identical in all nine versions. The new modelled instruments added in v2.00, v2.50 and v3.00
  are therefore not stored as preset tone records — they live in the application code and wave
  data.

At the code level, our alignment of consecutive payloads (anchored so that insertions and
deletions do not desynchronise the comparison) is consistent with these release notes: the
feature releases (v2.00, v2.50, v3.00) grow the payload by tens to hundreds of kilobytes and
introduce many new code regions, while the pure bug-fix releases (v2.01, v2.03, v2.51) change
far less — v2.51 in particular differs from v2.50 by only a handful of bytes.

The sizes behind this comparison, and how the alignment works, are on
[Version feature map](../analysis/internals/version-feature-map.md).

## Earlier point releases (not in our analysed set)

From the published histories, before v1.10: v1.02 introduced pattern/kit import and export, a
batch sample import, and a computer "storage mode" for writing to the SD card directly; v1.03
improved fader and kit-switch responsiveness and trigger-out behaviour, and fixed external-clock
effect sync; v1.04 fixed tap tempo; v1.05 fixed a sample-playback problem after an optimize
operation. These are listed for completeness; we have not analysed their images.

## Status

Draft. The feature and fix descriptions are reworded summaries and may omit minor items; the
"where our analysis places it" column reflects our own cross-version comparison and is the
part most specific to this project.
