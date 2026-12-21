---
title: The SysEx monitor
summary: A small custom-firmware patch that turns the TR-8S into a live memory and debug probe over USB-MIDI SysEx — read, write, call, and DMA boot-ROM — plus how to build and flash it key-free from your own decrypted image.
status: draft
sources:
  - src/cfw/features/monitor/
  - src/cfw/tools/
  - src/cfw/host/tr8s_monitor.py
parent: Guides
nav_order: 9
---

# The SysEx monitor

The monitor is a small clean-room firmware **patch** (our own code) that adds a
USB-MIDI SysEx command channel for live research on your own unit: read memory
(including the DSP aperture), write memory, call a function, and stage a boot-ROM
read over DMA. It is one hook plus one code body; it answers over the stock
host-reply route and chains back to stock handling for any frame that is not its
own.

It is **bring-your-own-firmware**: you supply your own decrypted image, and the
whole build-and-flash path needs **no key**.

## What the patch does

- **Hook:** the single Thumb branch at `0x60007E18` (a step on the live editor
  SysEx receive path) is repointed to our body; the body branches back to the
  stock target `0x60079B72` when a frame is not ours.
- **Body:** placed in the all-zero TONE-table tail cave
  `0x60252F64`–`0x602575FC`. The injector verifies the cave is all-zero first and
  gates the result so **only** the cave, that one branch, and the declared data
  patches differ from your input image.
- **Reply route:** the stock CORE0→host path (the same route the stock Identity
  reply uses).

## The protocol

Requests are DT1 frames with a nibble-encoded payload:

```
F0 41 10 00 00 00 45 12 | 7D <subcmd> 00 00 | <payload nibbles> | <ck> F7
```

| subcmd | command | payload (big-endian) |
|--------|---------|----------------------|
| `0x00` | PING | — (reply carries the build marker `0x0320`) |
| `0x01` | PEEK | `addr`(4) `len`(2) |
| `0x02` | POKE | `addr`(4) `data`(n) |
| `0x03` | CALL | `addr`(4) `r0..r3`(4 each) |
| `0x04` | DMA  | `src`(4) — boot-ROM window only; stages 64 bytes |

Replies are `F0 7D <subcmd> <nibbles> F7`; a rejected request answers
`F0 7D 7E F7`. Reads, writes, calls, and DMA are each gated to sane address
ranges on the device.

## Build and flash (key-free)

You need your own **decrypted** v3.00 App1 image. Obtaining it is your own step
and is deliberately not part of this repository. Everything after is key-free:

```sh
python3 -I src/cfw/tools/apply.py \
    src/cfw/builds/monitor-v3.00/build.json \
    <your-decrypted-image.bin> \
    <any-TR-8S-update-file.bin> \
    --out monitor_keyless_up.bin
```

This compiles the body, injects it into your image (minimal-diff gated),
emulates the result as a safety check, and wraps it in a **keyless**
(control-word-0) container — a plaintext image the TR-8S loads without the key.
You flash `monitor_keyless_up.bin` yourself; see
[Update procedure](update-procedure.md) and
[Safety and recovery](safety-and-recovery.md). The boot splash then reads
`libre-tr8s` / `mon 0.1 r3.00`.

## Talking to it

The host client is `src/cfw/host/tr8s_monitor.py` (needs a MIDI backend). After
flashing, `PING` returns the `0x0320` marker; `PEEK`/`POKE`/`CALL`/`DMA` behave
as above.

## How it is tested

`src/cfw/tests/test_monitor_golden.py` is self-contained: it loads **only** the
compiled body into an emulator (no firmware image), runs every command, and
asserts the replies against locked golden values. It needs no Roland files and
runs in CI. When a cross-compiler is present it also re-compiles the C and checks
it reproduces the committed body.

## Scope

This is a research tool for your own hardware. It is powerful (arbitrary read,
write, call); use it deliberately. Nothing here decrypts, encrypts, or ships any
Roland firmware, key, or method.
