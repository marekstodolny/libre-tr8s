# monitor — USB-MIDI SysEx research monitor

A small C patch that turns the TR-8S into a live memory/debug probe over USB-MIDI
SysEx: read (PEEK, including the DSP aperture), write (POKE), call a function
(CALL), and stage a boot-ROM read over DMA (DMA). One hook, one cave body, replies
via the stock host route.

## The patch

- **Hook:** the one Thumb BL at `0x60007E18` (a step on the live editor SysEx
  receive path) is repointed to our cave body; the body chains back to the stock
  target `0x60079B72` for any frame that is not ours.
- **Body:** placed in the TONE-table tail cave `0x60252F64`..`0x602575FC`
  (all-zero in stock; the injector verifies that before use).
- **Reply route:** the six stock host-path calls (see
  `../../targets/tr8s-v3.00/symbols.monitor.ld`) — the same route the stock Identity
  reply uses to send from CORE0 to the host.

## Protocol

Request (inbound DT1), nibble-encoded payload:

```
F0 41 10 00 00 00 45 12 | 7D <subcmd> 00 00 | <payload nibbles> | <ck> F7
```

| subcmd | command | payload |
|--------|---------|---------|
| 0x00 | PING  | — (reply carries the build marker 0x0320) |
| 0x01 | PEEK  | addr(4) len(2), big-endian |
| 0x02 | POKE  | addr(4) data(n) |
| 0x03 | CALL  | addr(4) r0..r3 (4 each) |
| 0x04 | DMA   | src(4) — boot-ROM window only; stages 64 bytes |

Reply: `F0 7D <subcmd> <nibbles> F7`; NAK: `F0 7D 7E F7`. Read/write/call/DMA are
gated to sane address ranges device-side.

## Build & flash (bring your own firmware)

You need your own **decrypted** v3.00 App1 image (the decrypt step is yours and
lives outside this repo). Then, key-free:

```
python3 -I src/cfw/tools/apply.py src/cfw/builds/monitor-v3.00/build.json \
    <your-decrypted.bin> <your-update-file.bin> --out monitor_keyless_up.bin
```

That builds the body, injects it into your image (minimal-diff gated), and packs a
keyless (control-word-0) container you flash yourself. The host client is in
`../../host/tr8s_monitor.py`.

## Boot splash

Build-level versioning (see `../../builds/monitor-v3.00/build.json`): the splash
reads `libre-tr8s` / `mon 0.1 r3.00`.
