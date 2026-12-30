---
title: Parameters — ids, record offsets, and consumers
summary: Parameter ids map to record offsets and the located readers (serializer, exporter, display formatter); CORE0 reads INST parameters for storage and display, and CORE1 reads the kit through shared pointers to drive the sound.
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
them, and states a key finding: on CORE0, instrument parameters are read **only** for storage and display.
The code that uses them for sound is CORE1's, which is in the same image.
Addresses (v3.00 ARM image, base `0x60000000`) are evidence only.

## The record layout (anchors)

- The **kit record** is `0x520` bytes. Within it, each **instrument block** is `0x34` bytes at
  `kit + 0x184 + 0x34 * (n-1)`. The tone/model id is at `+0x00` (two
  bytes). The common controls have a byte each at `+0x02..+0x0B`, followed by the category lock at
  `+0x0C` and reserve bytes. `PARAM00..23` (24 single bytes) start at `+0x1C`. [observed]
- A parameter-name catalog (around `0x600A42D4` / `0x600A4DA0`) is indexed by parameter id and
  gives each field its name. Tune, Decay, Level, Gain, Pan, Reverb Send, Delay Send, LFO Sw, LFO and
  LFO Depth are parameters of their own, listed before PARAM00. They are not aliases of
  PARAM00..09. PARAM00..23 are the model-specific controls. [observed]
- *Correction:* earlier versions of this page put the ten common controls in PARAM00..09. The layout
  here matches [the kit record page](../formats/kit-tone-pcmt-records.md).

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
| `+0x02..+0x0B` | Tune, Decay, Level, Gain, Pan, Reverb Send, Delay Send, LFO Sw, LFO, LFO Depth (10 × 1 byte) | same |
| `+0x0C..+0x1B` | CATEGORY LOCK + reserve | same |
| `+0x1C..+0x33` | PARAM00..23 (24 × 1 byte) | same |

## The key finding: the audio consumer is on CORE1

No CORE0 routine reachable from the kit anchors reads the instrument block and writes voice state or
issues a DSP command. The per-parameter descriptor/enum metadata is consumed **only** by the
display formatter, and the serializer treats the record as opaque. Therefore, within the located
code, **every** instrument parameter is "read but with no visible synth effect" — read for
storage and display only. [observed, T12]

CORE1 reads the kit itself. [observed]

1. CORE0 publishes the addresses of the kit bank and the live kit in shared memory, at `0x60BFFF08`
   and `0x60BFFF0C` (`0x600512DE`), and tells CORE1 which parameters changed.
2. CORE1 reads the selected kit through those pointers (`0x0110491C`) and acts on each change
   (`0x01104D48`). It is a separate link target inside the same image, so a search for references from
   the CORE0 kit code does not find it.

Per-sample synthesis still runs on the DSPs. How each parameter becomes DSP values has not been traced.

## How a parameter edit reaches the model (context)

Parameter edits arrive through the UI event system: an encoder turn posts an event into a ring
queue, which the event pump dispatches to the current page; unhandled control events route to a
parameter-engine object. [observed, T11] That engine commits the value into the parameter model;
the kit-record readers above then see it when they serialize or format.

## Known / inferred / unknown

- **Known (observed):** the kit/instrument record layout; the parameter-name catalog; the three
  located readers (serializer, exporter, display formatter) and their destinations; that the
  metadata tables are display-only.
  On CORE1: that it reads the live kit through pointers from CORE0.
- **Unknown:** what the reserve bytes at `+0x0D..+0x1B` hold; the path from each parameter to a DSP.
