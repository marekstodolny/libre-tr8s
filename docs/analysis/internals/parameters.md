---
title: Parameters — ids, record offsets, and consumers
summary: Parameter ids map to record offsets and the located readers (serializer, exporter, display formatter); within reachable code INST parameters are read for storage and display only, and the audio consumer is on the DSP side, off-image.
status: draft
sources:
  - tr8s-team-update/tasks/done/T12-parameter-consumption.md
  - tr8s-team-update/tasks/done/T11-page-system.md
  - tr8s/analysis/param_dump.md
  - tr8s/analysis/param_enums.md
parent: Internals
grand_parent: Analysis
nav_order: 6
---

# Parameters: ids, offsets, and who reads them

This note maps instrument/kit parameters to their record offsets and to the code that reads
them, and states a key finding: within the code reachable from the kit data model, instrument
parameters are read **only** for storage and display — the audio consumer is not in this image.
Addresses (v3.00 ARM image, base `0x60000000`) are evidence only.

## The record layout (anchors)

- The **kit record** is `0x520` bytes. Within it, each **instrument block** is `0x34` bytes at
  `kit + 0x184 + 0x34 * (n-1)`. An instrument's parameters `PARAM00..23` (24 single bytes) start
  at block `+0x1C`; the tone/model id is at `+0x00`; `+0x04..+0x1B` hold a category-lock field
  and reserve bytes. [observed, T12]
- A parameter-name catalog (around `0x600A42D4` / `0x600A4DA0`) is indexed by parameter id and
  gives each field its name. Friendly aliases exist for the first ten: PARAM00 = Tune,
  01 = Decay, 02 = Level, 03 = Gain, 04 = Pan, 05 = Reverb Send, 06 = Delay Send, 07 = LFO Sw,
  08 = LFO, 09 = LFO Depth; PARAM10..23 are the model-specific control knobs. [observed, T12]

## The located readers (and where each value goes)

Every reader of an individual kit/instrument parameter **field** that could be located lives in
the data-model layer — not in a synth-voice path: [observed, T12]

- **Record serializer / locator** — computes a record pointer from a section id and a stride
  (`index * 0x520` for kit) and copies the record as an **opaque block** between the staging
  bank and the resident bank. No per-field interpretation. Destination: the SD file / bank.
- **Exporter** — the `.tsv`/`.txt` writers read each field byte and hand it, with its parameter
  id, to a value formatter. Destination: column text.
- **Value formatter** — indexes a per-parameter descriptor table and an enum table by parameter
  id and renders the raw byte to display text. Those metadata tables are referenced **only** by
  this formatter; the parameter-interpretation path is display-only. Destination: screen / file
  string.

So the demonstrable destination of each instrument field, within reachable code, is (a) an
opaque copy to/from the SD record, and (b) display/export text. [observed, T12]

### Field map (instrument block, 0x34 bytes)

| record offset | field | reader → destination |
|---|---|---|
| `+0x00` | Tone / model id | serializer / export / display → SD, text |
| `+0x04..+0x1B` | CATEGORY LOCK + reserve | same |
| `+0x1C..+0x33` | PARAM00..23 (24 × 1 byte) | same |

## The key finding: no reachable audio consumer

No routine reachable from the kit anchors reads the instrument block and writes voice state or
issues a DSP command. The per-parameter descriptor/enum metadata is consumed **only** by the
display formatter, and the serializer treats the record as opaque. Therefore, within the located
code, **every** instrument parameter is "read but with no visible synth effect" — read for
storage and display only. [observed, T12]

The real voice mapping is **off this image**: it runs on the DSP side (the kit code's literal
pools reference DSP-facing peripheral addresses such as `0x50000020` / `0x50000110`, and the
sample-playback note shows per-sample synthesis runs on the BMC DSP co-processor). Pinning the
voice application needs the voice-trigger path, not the kit data model. [observed/inferred, T12]
This is consistent with the parameter *values* reaching the DSP through a separately built
voice-parameter structure rather than through the kit-record readers. [inferred, T12]

## How a parameter edit reaches the model (context)

Parameter edits arrive through the UI event system: an encoder turn posts an event into a ring
queue, which the event pump dispatches to the current page; unhandled control events route to a
parameter-engine object. [observed, T11] That engine commits the value into the parameter model;
the kit-record readers above then see it when they serialize or format.

## Known / inferred / unknown

- **Known (observed):** the kit/instrument record layout; the parameter-name catalog; the three
  located readers (serializer, exporter, display formatter) and their destinations; that the
  metadata tables are display-only.
- **Inferred:** parameter values reach the DSP via a separate voice structure; the DSP-facing
  peripheral literals are the handoff.
- **Unknown:** the exact byte split of `+0x00..+0x1B`; the off-image DSP consumer that applies a
  parameter to a voice.
