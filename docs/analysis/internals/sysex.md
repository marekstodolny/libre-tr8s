---
title: MIDI / SysEx — receive, parse, dispatch, reply, and the model-byte resolution
summary: The USB-MIDI and DIN receive path, the DT1/RQ1 frame shape and where a message lands, and the resolution of the 1-byte-0x4E vs 4-byte-00-00-00-45 model contradiction — the real traffic is handled by a second, table-driven SysEx engine in the TCM module.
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

This note maps how incoming MIDI/SysEx reaches a data structure inside the firmware, how a reply
is emitted back to the host, and how an earlier contradiction over the device's model id is now
resolved. Addresses (v3.00 ARM image, base `0x60000000`) are cited as evidence only.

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

## Emitting a reply (the outbound path)

When the firmware answers a SysEx query, it does not write bytes straight to the USB endpoint.
The clearest worked example is the standard MIDI **Identity Reply** the unit returns to an Identity
Request (`F0 7E 7F 06 01 F7` → a reply observed on hardware). The reply is built as a small
**MIDI-message object**: a constructor copies the reply bytes into a heap buffer and records their
length, so a reply is not limited to a fixed size. That object is then handed to a **broadcast
dispatch** routine that fans it out to the active MIDI outputs — the `MidiOut` / `MidiOutUsb`
sinks named in the receive front-end — rather than to one hard-coded cable. The same outbound path
carries a DT1 reply to an RQ1 dump request. [observed]

This is distinct from the low-level, per-cable USB-MIDI sender that some code uses to push an
already-formed packet onto a single cable; the live reply path goes through the message-object +
broadcast dispatch above, which is why an Identity Reply reaches the host without naming a cable.
[observed/inferred]

For how a custom handler reaches this receive path and uses this reply route in practice — the hook
site, the one sender that reaches the host, the request framing, and the dead-ends to skip — see
[SysEx round-trip](sysex-live-roundtrip.md).

## Model byte `0x4E` vs. `00 00 00 45` — RESOLVED: two engines

This was recorded as an open contradiction; hardware testing has now resolved it. **There are two
independent inbound SysEx engines, and the real device traffic is handled by the one in the TCM
module, not by the `0x4E` path in the main image.** Both forms below are real; they belong to
different engines.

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

**What the two engines are:**

1. The **main-image engine** keys on the 1-byte model `0x4E` (`F0 41 10 4E ...`) and its
   out-builder emits the same `0x4E`. [observed, T14]
2. The **TCM-module engine** (a second SysEx receive engine in the relocated fast-memory module,
   described below) is table-driven: its manufacturer-dispatch branches on the manufacturer byte
   (`0x41` Roland, `0x7E`/`0x7F` universal, `0x20`) and then on the address, rather than comparing
   a literal model id — which is why no `00 00 00 45` template exists as a literal in the image.
   The real editor/host traffic (`F0 41 10 00 00 00 45 12/11 ...`) is routed here. [observed]

**Hardware confirmation.** A standard MIDI **Identity Request** (`F0 7E 7F 06 01 F7`) sent to the
unit over USB returns an Identity Reply (`F0 7E 10 06 02 41 45 03 00 00 00 03 00 00 F7` — Roland
`41`, device family `45 03`, firmware `03 00 00`). A universal `0x7E` frame like that is dispatched
by the TCM engine's own manufacturer branch, so a live reply is direct evidence that **this is the
engine actually serving inbound SysEx on hardware**, and that the real `00 00 00 45` Roland frames
(same dispatch, the `0x41` branch) are consumed here too. The `0x4E` main-image path is a separate,
secondary receive path that the editor traffic never exercises.

A stray `F0 41 10 22 12 ...` run also appears as unreferenced embedded data in the image (model
`0x22`); it is not reached by code and is treated as coincidental. [observed, T14]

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

**Confirmed:** this is the engine that serves inbound SysEx on hardware. The emulator work above
showed framing-level acceptance; the live Identity-Request reply (see the resolution above) closes
the remaining gap by exercising this engine's manufacturer dispatch on the real unit. The `0x4E`
main-image path is the secondary one. The manufacturer-dispatch here validates framing, then
branches on the manufacturer byte (`0x41` Roland → the Roland DT1/RQ1 handler, `0x7E`/`0x7F`
universal, `0x20`), decoding the Roland address downstream.

## Known / inferred / unknown

- **Known:** the USB-MIDI receive ring and CIN-based reassembly; the DT1/RQ1 frame shape, the
  command bytes, the packed-address and checksum math; where a parsed message lands; the compact
  control variant. The two inbound engines, and that the live one is the TCM-module engine
  (hardware-confirmed by the Identity-Request reply). The outbound reply path: a MIDI-message
  object broadcast to the active outputs, the mechanism behind the live Identity Reply.
- **Inferred:** the driver→handler edge (through a C++ vtable).
- **Unknown / unresolved:** the consumer that interprets a decoded DT1 address and writes it into
  the parameter model.
