---
title: Panel input map
summary: "Front-panel buttons, encoders, knobs, faders and pressure pads: frame formats and observed control IDs on the runtime sub-CPU link."
status: draft
sources:
  - clean-room analysis of the v3.00 application image and embedded sub-CPU image
  - read-only channel-4 capture on a TR-8S running v3.00
parent: Internals
grand_parent: Analysis
nav_order: 29
---

# Panel input map

Most front-panel controls are scanned by the panel sub-CPU and reported to the main processor over
serial channel 4. A few modifier keys are scanned directly by the main CPU as GPIO inputs. This page
is the consolidated map of the observed frame types and control IDs. The link setup and the
sub-CPU's event loop are described in [Sub-CPU](sub-cpu.md).

## Frame formats (observed)

The sub-CPU sends 8-bit bytes at runtime; one-byte heartbeats can appear between frames.

```
FC / FE              one-byte periodic heartbeat (not a control)
80 <id> <state>      button change; state 1 = press, 0 = release
92 <id> <d+40>       relative encoder delta; d+40 is signed around 0x40
90 <id> <low7>       absolute value 0x00..0x7F
91 <id> <high7>      absolute value 0x80..0xFF = high7 + 0x80
A0/A1 <group> <low7> absolute/event group 0 (bit 0 of status carries value bit 7)
A2/A3 <group> <low7> absolute/event group 1 (bit 0 of status carries value bit 7)
```

For `90`/`91`, the first data byte is the control ID and the second is the low seven bits of the
value; `91` means value bit 7 was set and stripped. For `92`, `0x40` is zero (`0x41` = +1,
`0x3F` = -1).

## Buttons (`80` frames)

All button IDs observed so far are in `0x00..0x38`. Each press gives `80 <id> 01` and each release
gives `80 <id> 00`.

| Control | ID |
|---|---|
| Step buttons 1..16 (N maps to N-1) | `0x00..0x0F` |
| Pattern buttons A..H | `0x10..0x17` |
| BD, SD, LT, MT, HT, RS, HC, CH, OH, CC, RC | `0x18..0x22` in that order |
| ACCENT STEP | `0x23` |
| START/STOP | `0x24` |
| MUTE | `0x25` |
| MANUAL TRIG | `0x26` |
| AUTO FILL ON | `0x27` |
| MASTER FX ON | `0x28` |
| UTILITY | `0x29` |
| COPY | `0x2A` |
| CTRL SELECT | `0x2B` |
| SAMPLE | `0x2C` |
| INST | `0x2D` |
| KIT | `0x2E` |
| ENTER | `0x2F` |
| WRITE | `0x30` |
| PTN SELECT | `0x31` |
| TR-REC | `0x32` |
| MOTION REC | `0x33` |
| MOTION ON | `0x34` |
| SUB | `0x35` |
| LAST | `0x36` |
| INST PLAY | `0x37` |
| INST REC | `0x38` |

### Main-CPU GPIO keys

**SHIFT** and **CLEAR** do not appear on channel 4. The main CPU scans them directly as GPIO
inputs (active low on GPIO `0x4002621C` bits 17 and 18) and gives them main-CPU key IDs:

| Key | Main-CPU key ID | GPIO source |
|---|---|---|
| SHIFT | `0x39` | `0x4002621C` bit 17 |
| CLEAR | `0x3A` | `0x4002621C` bit 18 |
| POWER_OFF (rear switch) | `0x3B` | `0x4002620C` bit 9 |

Because SHIFT/CLEAR are not sent to the sub-CPU, shifted combinations do not create distinct
sub-CPU button IDs. The sub-CPU still reports the other button's normal ID (for example KIT `0x2E`);
the main CPU combines its own SHIFT state with that event to enter the shifted menu.

## Relative encoders (`92` frames)

| Encoder | ID | Value |
|---|---|---|
| VALUE | `0x00` | signed relative delta around `0x40` |
| TEMPO | `0x01` | signed relative delta around `0x40` |

Fast rotations produce larger deltas (observed roughly `-8..+6` for TEMPO).

## Absolute controls (`90`/`91` frames)

These are 8-bit absolute values covering `0x00..0xFF`.

### Instrument lanes

| Lane | LEVEL fader | CTRL knob | DECAY knob | TUNE knob |
|---|---:|---:|---:|---:|
| BD | `0x00` | `0x01` | `0x02` | `0x05` |
| SD | `0x03` | `0x0C` | `0x0E` | `0x0F` |
| LT | `0x09` | `0x0D` | `0x0A` | `0x0B` |
| MT | `0x08` | `0x11` | `0x12` | `0x15` |
| HT | `0x10` | `0x1D` | `0x1F` | `0x1E` |
| RS | `0x13` | `0x1A` | `0x1B` | `0x2E` |
| HC | `0x19` | `0x2A` | `0x2D` | `0x2F` |
| CH | `0x18` | `0x29` | `0x28` | `0x2B` |
| OH | `0x21` | `0x27` | `0x26` | `0x24` |
| CC | `0x20` | `0x23` | `0x25` | `0x22` |
| RC | `0x35` | `0x31` | `0x30` | `0x33` |

### Global controls

| Control | ID | Notes |
|---|---:|---|
| ACCENT LEVEL | `0x04` | 0..255 |
| EXT IN | `0x06` | 0..255 |
| VOLUME | `0x07` | 0..255 |
| DELAY LEVEL | `0x14` | 0..255 |
| DELAY FEEDBACK | `0x16` | 0..255 |
| REVERB | `0x17` | 0..255 |
| DELAY TIME | `0x1C` | 0..255 |
| MASTER FX CTRL | `0x2C` | 0..255 |
| SHUFFLE | `0x32` | 0..255 (same number as TR-REC, different frame class) |
| AUTO FILL IN | `0x34` | step index 0..5: 32,16,12,8,4,2 (observed 1..5 for 16..2; 32 = 0 inferred) |

## Pressure-sensitive pads (`A0`..`A3` frames)

One pressure-sensitive pad was observed to emit two interleaved streams per hit:

- Group 0 (`A0`/`A1`): contact/gate — `7F` while touched, `00` on release.
- Group 1 (`A2`/`A3`): pressure/aftertouch — starts at `7F`, then decays through intermediate
  values (a light hit gave `3C`, `0C`; harder hits gave `59`, `52`, `14` or `59`, `31`) and returns
  to `00` after release.

The physical pad numbering and mapping of the remaining pads are not yet established.

## Known unknowns

- Physical pad numbering for the pressure-sensitive pads.
- Exact `AUTO FILL IN` `0x00` value for the 32 step was inferred rather than captured.
- Not every control ID in the ranges above is necessarily used; only the controls listed here were
  identified.
