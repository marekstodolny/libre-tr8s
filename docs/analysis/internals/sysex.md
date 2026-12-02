---
title: MIDI / SysEx — receive, parse, dispatch, and the model-byte contradiction
summary: The USB-MIDI and DIN receive path, the DT1/RQ1 frame shape and where a message lands, and the unresolved contradiction between the firmware's 1-byte model id 0x4E and the hardware-verified 4-byte 00 00 00 45.
status: draft
sources:
  - tr8s-team-update/tasks/done/T14-midi-sysex.md
  - tr8s/analysis/sysex.md
  - tr8s/analysis/queue/T17-sibling-repos-survey.md
parent: Internals
grand_parent: Analysis
nav_order: 4
---

# MIDI and SysEx: receive, parse, dispatch

This note maps how incoming MIDI/SysEx reaches a data structure inside the firmware, and flags
an open contradiction over the device's model id. Addresses (v3.00 ARM image, base
`0x60000000`) are cited as evidence only.

## Receive front-end

- **USB-MIDI** arrives as 32-bit USB-MIDI event packets in a 1024-entry ring (control struct
  near `0x20083B6C`, data array near `0x20090AF8`). A dequeue routine runs in a short critical
  section and returns one packet at a time. [observed, T14]
- **SysEx reassembly** switches on the USB-MIDI Code Index Number (CIN) in the packet's first
  nibble: CIN 4 = SysEx body (3 bytes), 5/6/7 = SysEx end with 1/2/3 trailing bytes. Bytes are
  appended to a stream buffer. Channel-voice CINs (8–E) are used directly from the packet rather
  than reassembled, because the CIN already types the message — so there is no classic
  running-status byte-stream state machine on the USB path. [observed, T14]
- A poll loop drains packets into the reassembler. **DIN** and **USB** plus a thru path are all
  present (string tags `MidiIn` / `MidiOut` / `MidiOutUsb` / `USBMidiThru`). [observed, T14]

The last hop from the USB/UART driver into the top-level handler is reached through the C++
MIDI-RX object/vtable layer, so that single edge is structural, not a statically pinned call.
[observed/inferred, T14]

## The DT1 / RQ1 engine

The main SysEx engine validates a Roland bulk frame and copies its payload into a global
receive object (near `0x2009B498`): a byte count at `+0`, data at `+4`, up to 0xFF payload
bytes. [observed, T14] That object is the "data structure" an incoming SysEx message reaches.

### Frame shape (as the firmware code parses it)

```
F0  41  10  4E  <device>  <cmd>  <addr: 4 x 7-bit>  <data...>  <sum>  F7
```

- `F0` start; `41` Roland manufacturer id; `10` device; `4E` model id (see the contradiction
  below); a configurable device-id byte is also verified. [observed, T14]
- `<cmd>`: `0x11` = **RQ1** (dump request), `0x12` = **DT1** (data set). RQ1 carries a 4-byte
  address plus a 4-byte size; DT1 carries a 4-byte address plus data. Each address byte is a
  7-bit value, assembled into Roland's 28-bit packed address. [observed, T14]
- `<sum>`: the Roland running checksum — `(128 - (sum of address+data bytes & 0x7F)) & 0x7F`.
  [observed]

The response/out builder writes the symmetric DT1 frame:

```
F0 41 10 4E 12 <packed addr> <data> <sum> F7
```

[observed, T14]

A separate, shorter **compact control** SysEx (`F0 41 60 <4 packed bytes> F7`) exists for
real-time DSP control, distinct from the address-mapped DT1/RQ1 engine. [observed, T14]

### Message classes and owners

| class | owner |
|---|---|
| SysEx DT1 (`... 12`) | main engine → accumulate into the global receive object |
| SysEx RQ1 (`... 11`) | main engine (dump-request branch) |
| compact control (`F0 41 60 ... F7`) | the DSP-control parser |
| USB SysEx stream (CIN 4–7) | the reassembler |
| channel voice (USB CIN 8–E) | used directly from the USB-MIDI packet |

## Open contradiction: model byte `0x4E` vs. `00 00 00 45` — UNRESOLVED

There is a genuine, still-unresolved discrepancy over the TR-8S model identifier. Both forms are
presented here; neither is dismissed.

- **The firmware receive path keys on a 1-byte model id `0x4E`** at the fourth frame byte
  (`F0 41 10 4E ...`), and the response builder emits the same `0x4E`. This is read directly
  from the parser and the out-builder in the v3.00 image. [observed, T14]
- **Hardware-verified device traffic uses a 4-byte extended model `00 00 00 45`.** Captured real
  sessions (parsed from MIDI-monitor archives of this unit's own editor sessions, 4,175 frames)
  show `41 10 | 00 00 00 45 | <cmd> | <addr...>`, and the independent `tr8s-studio` project —
  which reads and writes every pattern and kit byte-exact over SysEx, verified against hardware
  — documents the same `F0 41 <dev> 00 00 00 45 12/11` framing. [observed, sysex.md / T17]

Note that these are not the same byte with a different length: **`0x4E` and `0x45` differ.**
Both are attested — the firmware code path we disassembled on one side, captured device traffic
and an independent hardware-verified client on the other.

**Possible readings (none confirmed):**

1. The unit accepts more than one dialect. The firmware itself already carries a third
   (compact) form, so multiple accepted framings is plausible — but that would not by itself
   explain the `0x4E` vs `0x45` value difference. [inferred]
2. The `0x4E` path we located is one of several receive paths, and the `00 00 00 45` frames are
   consumed by a different parser/table we have not pinned. The SysEx layer appears to be
   table-driven (addresses dispatched through range tables rather than compared against literal
   constants), and no `00 00 00 45` frame template was found as a literal in the image — frames
   are built byte by byte. [observed/inferred, sysex.md]
3. One side is firmware-version dependent (the captures are from an earlier firmware than v3.00;
   the `tr8s-studio` data is verified on fw 2.51). [inferred]

**Action before relying on either value:** confirm which byte the firmware receive path actually
matches on real hardware, and whether a second parser consumes the 4-byte form. Until then, the
model id is recorded as **contradictory and unresolved**. A stray `F0 41 10 22 12 ...` run also
appears as unreferenced embedded data in the image (model `0x22`); it is not reached by code and
is treated as coincidental. [observed, T14]

## A second receive engine in the TCM module

The relocated TCM module (see [TCM module](tcm-module.md)) holds its own SysEx engine, separate
from the main-image parsers above. All addresses are v3.00.

| Address | Role |
|---|---|
| `0x01008722` | frame validator: at least 4 bytes, starts `F0`, all middle bytes 7-bit, ends `F7` |
| `0x01008754` | dispatch point: validates, then branches on the manufacturer byte (`41` Roland, `7E` and `7F` universal, `20`) |
| `0x01008686` | Roland handler: checksum gate, 28-bit address decode, split on command `11` (RQ1) or `12` (DT1) |
| `0x01008280`, `0x010082FE` | frame builder and its checksum-and-`F7` finaliser |

**Observed:** replaying all 2,066 unique frames from four of our MIDI-monitor captures of the
unit's own editor sessions through the validator and dispatch point, in the emulator, got every one
accepted at the framing and manufacturer level. **Observed:** no code in the image compares the
bytes `00 00 00 45`, and no editor frame template exists as a literal. The main-image parsers
for the other dialects (`F0 41 7D/7E`, `F0 41 60`, `F0 41 10 4E` and a fourth) do not accept the
editor's frames.

**Inferred:** this supports reading 2 above. The `0x4E` path is one of several, and the editor's
`00 00 00 45` frames are handled by this table-driven engine, which dispatches on the manufacturer
byte and the address rather than comparing a model id. It does not settle the question: acceptance
here is framing-level, so it does not prove the model bytes are ignored. The test meant to confirm
it on hardware failed for an unrelated reason (the TCM module page explains why), so the
question stays open.

## Known / inferred / unknown

- **Known:** the USB-MIDI receive ring and CIN-based reassembly; the DT1/RQ1 frame shape, the
  command bytes, the packed-address and checksum math; where a parsed message lands; the compact
  control variant.
- **Inferred:** the driver→handler edge (through a C++ vtable); possible multi-dialect SysEx.
- **Unknown / unresolved:** the `0x4E` vs `00 00 00 45` model-byte contradiction; the consumer
  that interprets a DT1 address and writes it into the parameter model.
