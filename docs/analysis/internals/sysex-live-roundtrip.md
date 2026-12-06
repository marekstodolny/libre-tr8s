---
title: SysEx round-trip — reaching the live path and replying to the host
summary: "How a custom inbound-SysEx handler reaches the firmware's live receive path and gets a reply back to the host over USB — the hook site, the one reply path that reaches the host, the request framing, and the dead-ends that produced weeks of silent flashes, so a contributor can skip them."
status: draft
sources:
  - our static analysis of the v3.00 application image
  - on-device tests of a code-cave insertion (observed on a unit)
parent: Internals
grand_parent: Analysis
nav_order: 20
---

# SysEx round-trip: reaching the live path and replying to the host

[MIDI / SysEx](sysex.md) describes how the firmware **receives** and parses a frame and how it
**emits** a reply. This page is the practical companion: what it takes for a *custom* handler to sit
on the live receive path, read the real editor/host traffic, and get an answer back to the host over
USB — and, just as useful, the specific dead-ends that cost weeks of silent flashes before a
round-trip worked. Addresses (v3.00 ARM image, base `0x60000000`) are cited as evidence only.

This is the code-insertion companion to the data-only change in [Debug menu](debug-menu.md). Read
[Safety and recovery](../../guides/safety-and-recovery.md) first, and test the exact patched bytes in
the [emulator](../../guides/emulator.md) before putting anything on a unit.

The modification itself is kept out of this public repo; what is recorded here is the clean-room
map — the live path, the one reply route, the framing — not a patch.

## The result (observed)

A minimal code-cave insertion — a short routine placed in a zero-filled gap in the image, reached by
re-pointing **one** existing call on the live receive path — booted and ran on a unit. With it, a host
sent a Roland SysEx request over USB and received a SysEx reply: a fixed "ping" reply, and then a
read that returned live memory bytes from the address the request named. So the whole chain below is
confirmed end-to-end, not merely traced.

## 1. Reaching the live receive path (ingress)

The single biggest time sink was hooking places the real traffic never reaches. Four wrong places,
one right one.

**Wrong:**

- **The main-image `0x4E` engine.** It keys on a 1-byte model id `0x4E` (`F0 41 10 4E …`). The real
  editor/host traffic is `F0 41 10 00 00 00 45 12 …` and never exercises it (see the model-byte
  resolution in [sysex.md](sysex.md)).
- **The TCM Roland handler `0x01008686` directly.** The relocated TCM SysEx engine (dispatch
  `0x01008754`, Roland handler `0x01008686`) *is* the live parser — but its island has no static
  callers; its receive entry is a callback installed in RAM at boot. A hook placed on those bytes is
  never statically reached, and a build that patched them was silent.
- **CORE1.** The second core *does* run (it is released from reset at boot — see
  [open-questions.md](../open-questions.md)), but its USB-MIDI module is dead code: the live editor
  path is CORE0, and the inbound-SysEx code placed in CORE1's image never executes.
- **A non-Roland envelope.** A bare `F0 7D …` request is discarded by the manufacturer-ID router
  before any handler sees it (see framing, below).

**Right:** hook the CORE0 class-3 branch of the receive classifier — the `BL` at `0x60007E18`
(classifier `0x60007DA6`), re-pointed to the inserted routine. Why this reaches the traffic: the
USB-MIDI reassembler stamps the message **class** from the USB-MIDI Code Index Number (CIN) of the
packet, *not* from the SysEx content, and the class-3 test keys on that stamp. A Roland DT1 whose
address happens to start with our marker byte classifies exactly like any editor frame, so it flows
through `0x60007E18` to the stock dispatcher. The hook sits on that `BL` and inspects the frame before
the stock dispatcher runs; a frame it does not claim is passed straight through, so the editor keeps
working.

## 2. Reachability is not the same as "the body works"

The second time sink: an emulator that runs the inserted **body** when execution is forced into it
proves only that the body is correct *if entered*. It does **not** prove execution gets there — the
boot copy that maps the code, and the runtime dispatch that would call it, are exactly what a
function-level harness skips. Several silent flashes passed emulation this way.

The rule that broke the streak: **prove reachability first.** The `0x60007E18` hook was the first
build where the request was shown to reach the hook (the class argument above) rather than assumed
to. For a hook in boot-copied code, also confirm the boot copy's source range actually covers the
bytes you patched before flashing — a TCM-island patch that the boot copy never carried was the
classic miss.

## 3. The request frame must be a complete Roland DT1 (with checksum)

A frame that is not byte-complete is dropped upstream, which looks exactly like a broken hook. Two
ways to get this wrong, both observed:

- A **non-Roland** envelope (`F0 7D …`) — dropped by the manufacturer-ID router.
- A **Roland** envelope missing the checksum or the address low bytes — dropped by the frame gate.

The shape the handler actually expects:

```
F0 41 10 00 00 00 45 12 | <7D> <subcmd> 00 00 | <payload: 2 nibbles per byte> | <sum> | F7
     Roland DT1 header         4-byte DT1 address        DT1 data                checksum
```

- Manufacturer `41`, device `10`, extended model `00 00 00 45`, command `12` (DT1).
- The 4-byte DT1 address is `7D <subcmd> 00 00`; `0x7D` is a reserved marker no real parameter uses.
  The marker therefore lands at frame **offset 8**, the sub-command at offset 9, and the payload at
  offset 12 — a hook reads those offsets, not the frame start.
- `<sum>` is the Roland running checksum over the address+data bytes,
  `(0x80 - (sum & 0x7F)) & 0x7F`. **Omit it and the firmware silently drops the frame.** A
  hand-built probe that skipped the checksum (and the `00 00`) produced a false "no reply" until the
  framing was corrected — always build requests with the real frame builder, never by hand.

## 4. Replying to the host — only one path reaches it

This was the longest dead-end: assuming any USB-MIDI sender reaches the host. It does not.

- **Cable senders are CORE1-only.** The low-level per-cable USB-MIDI sender (`0x600E9AFE`) and its
  cable veneers (e.g. `0x600E9BE8`, the cable-3 shim) live in CORE1's relocated module. A CORE0 hook
  can write their shared ring, but the drain doorbell is CORE1-private, so nothing is sent. Every
  cable number is equally silent — the cable is not the variable. (The one stock caller of the
  cable-3 shim is the dead `0x4E` responder, which is why copying it looked plausible and was wrong.)
- **The CORE0 mailbox is also host-dead.** The CORE0 mailbox enqueue (`0x0100D01C`) is drained by a
  CORE1 interrupt onto an *internal* engine bus, not the USB output. A reply built on it never leaves
  the box.
- **The one path that reaches the host is `0x60003970`** — the `0x800` broadcast lane that fans a
  MIDI-message object out to the active outputs, including `MidiOutUsb` (`… → 0x60004A84 → `
  MidiOutUsb). This is the exact path the stock **Identity Reply** uses, which is independently known
  to reach a host.

To emit on it, build the reply the way the stock Identity builder (`0x60006166`) does: construct a
MIDI-message object from the reply bytes — a constructor (`0x60079A14`) heap-allocates and copies the
byte count, so a reply may be any length — then hand it to the broadcast dispatch, and run the
matching destructors. Mirroring that sequence is what finally put a reply on the wire.

## 5. Diagnose over the transport you will actually use

A corollary of §4: a diagnostic that replies over a **dead** transport proves nothing — a silent
result cannot tell "hook not reached" from "transport can't deliver". The diagnostics built on the
cable and mailbox paths were therefore uninformative.

The diagnostic that worked was a **canary over the host path**: for any small frame reaching the
hook, echo the raw bytes the hook sees back through `0x60003970`, then pass the frame on. One flash
then answers three questions at once — the hook is reached, the host transport works, and the real
frame offsets are visible in the echo. Build a first-flash probe on the same route the feature will
use, never on one it won't.

## 6. Rule out the host and the medium before blaming the firmware

Two non-firmware causes were each mistaken for a code bug:

- A long "no file on SD" during earlier dump work was an SD **write-protect / media-read-only** lock,
  not a page or hook fault.
- The first live read appeared to **hang for over a minute**; it was transient host MIDI-port state
  immediately after a flash. Re-running returned instantly.

Before chasing the firmware: check the SD lock, re-open the host ports / re-run once, and confirm the
unit still answers a known-good request (the fixed ping) — if it does, the device is fine and the
problem is in the new path or the host, not a freeze.

## Pitfall summary

| Symptom | Cause | Avoid by |
|---|---|---|
| Silent, hook on `0x4E`/TCM-island/CORE1 | hooked a path the live traffic never reaches | hook the CORE0 class-3 `BL 0x60007E18` |
| Silent, emulator passed | body-when-entered proven, reachability not | prove execution reaches the bytes (boot copy + dispatch) |
| Silent, bare `F0 7D` | dropped by the manufacturer-ID router | wrap in a real Roland DT1 envelope |
| Silent, Roland frame still ignored | missing checksum / wrong length | build with the real frame builder; checksum + `F7` required |
| Silent on every cable | cable senders are CORE1-only | reply via `0x60003970` (broadcast → MidiOutUsb) |
| Silent on the mailbox | mailbox drains to an internal bus | same — `0x60003970` is the only host path |
| Diagnostic silent, inconclusive | it replied over a dead transport | canary over the host path |
| "Hang" / "no file" | host port state / SD write-protect | re-run, check the lock, confirm with a known-good request |

## Caution

Code insertion on the live path has now run on a unit (above) — one observation, not a guarantee.
Keep any change minimal: new code in unused space, one existing call re-pointed, no relocation of
tables consumed at boot (those are what hung earlier images — see
[Open questions](../open-questions.md)). Emulate the final patched bytes, keep a pristine stock
update for recovery, and read [Safety and recovery](../../guides/safety-and-recovery.md) first.
