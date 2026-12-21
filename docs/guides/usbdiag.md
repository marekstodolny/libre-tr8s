---
title: The USB diagnostic firmware (usbdiag)
summary: "A 100%-own standalone bare-metal image that enumerates as USB-MIDI and exposes safe diagnostics, read-only dumps, and a passive panel-input listener."
status: draft
sources:
  - src/cfw/features/usbdiag/
  - src/cfw/tools/build_standalone.py
  - src/cfw/host/usbdiag_host.py
  - src/cfw/runtime/crt0_standalone.s
parent: Guides
nav_order: 10
---

# The USB diagnostic firmware (`usbdiag`)

`usbdiag` is a **100%-own bare-metal standalone image** at `0x60000000` (entry
`_reset`). No Roland kernel, application or USB stack executes: it reuses our own
bare-metal panel bring-up and supplies its own minimal class-compliant USB-MIDI
device stack for the BMC USB controller (`0x40062000`), then speaks a small
diagnostic protocol over USB-MIDI SysEx.

- **USB identity:** VID `0x1209` / PID `0x0001` (placeholder), manufacturer
  `libre-tr8s`, product `usbdiag 0.6`.
- **Endpoints:** bulk OUT EP3, bulk IN EP4, one embedded MIDI cable (cable 0).
- **Boot splash:** `libre-tr8s` / `usbdiag 0.6 cfw`.
- **Source:** [`src/cfw/features/usbdiag/`](../../src/cfw/features/usbdiag/README.md)
  (the feature README has the full wire protocol and command reference).

> **Recoverable throughout.** The first-stage loader and recovery bank are
> untouched by an application-slot flash; re-flashing the stock update restores
> normal operation. See [Safety and recovery](safety-and-recovery.md) and
> [Update procedure](update-procedure.md). Owner flashes; no tool in this repo
> performs the physical flash.

## Get it: download and flash

Most people never build anything — download the released image and flash it:

1. **Download** the latest `usbdiag` image (the `.bin` asset) from the
   [releases page](https://github.com/marekstodolny/libre-tr8s/releases/latest).
2. **Flash it** onto your own unit through the normal Roland update path — see
   [Update procedure](update-procedure.md) and [Safety and recovery](safety-and-recovery.md).
   You flash it yourself; no tool here performs the physical flash, and re-flashing the stock
   update always restores normal operation.
3. **Talk to it** from your computer over USB-MIDI with the Python host CLI — see
   [Host CLI](#host-cli) below.

Prefer to build it yourself instead? See [Build from source](#build-from-source-optional).

## Safety model

The **default build is deliberately RAM-only** and cannot write persistent
storage:

- `POKE` is restricted to SDRAM scratch (`>= 0x60010000`) and SRAM.
- `MMIO POKE` and `CALL`/uploaded code are **compiled out** unless the image is
  built with `USBDIAG_ENABLE_UNSAFE=1` (for example via a `defines` entry in a
  private build JSON).
- `PEEK`, `DMA`/`DMA2`, `STATUS`, `CPUINFO`, `LCD`/`LCDRAW`, `REATTACH`, and the
  read-only persistent-store dumps `SPIFLASH`/`NOR`/`SUBCPU` are read-only or
  volatile-panel/USB operations. The dump paths contain no erase, program or
  write-enable opcode, and the mask boot ROM at `0x01200000` is hardware
  read-only.
- `PANEL` is a passive listener on serial channel 4: off by default, no reset of
  the panel sub-CPU, no TX, and only a bounded 128-byte RAM capture ring.

**Do not enable `USBDIAG_ENABLE_UNSAFE=1` casually.** It enables MMIO writes
(including the boot SPI flash and SD-card controller windows) and privileged
uploaded code. Either can erase or corrupt boot flash, the NOR sample store, or
an SD card, and can hang peripherals. The compiler emits a `#warning` in an
unsafe build.

## Protocol overview

The wire protocol uses a bare standalone SysEx envelope over USB-MIDI:

```
request:  F0 7D <cmd> <payload...> F7
reply:    F0 7D <cmd> <payload...> F7
NAK:      F0 7D 7E F7
```

Binary fields are nibble-encoded (each byte becomes two 7-bit-safe bytes, high
nibble then low nibble); multi-byte integers are big-endian. The firmware also
accepts the legacy DT1-wrapped request envelope used by the stock monitor.

| cmd | name | purpose |
|-----|------|---------|
| `0x00` | `PING` | protocol version / liveness |
| `0x01` | `PEEK` | read memory within gated regions (len <= 128) |
| `0x02` | `POKE` | write RAM (SDRAM scratch / SRAM in the default build) |
| `0x03` | `CALL` | call Thumb code (unsafe build only) |
| `0x04` | `DMA` | legacy fixed 64-byte mask-ROM read |
| `0x05` | `STATUS` | 16-byte status record |
| `0x06` | `LCD` | write one LCD row |
| `0x07` | `REATTACH` | D+ detach / re-attach |
| `0x08` | `DMA2` | mask-ROM read of 1..64 bytes |
| `0x0A` | `LCDRAW` | raw ST7036 command/data pairs |
| `0x0B` | `CPUINFO` | SCB/core register snapshot |
| `0x0C` | `SPIFLASH` | read-only boot SPI flash read (<= 128 bytes) |
| `0x0D` | `NOR` | read-only external NOR flash read (<= 128 bytes) |
| `0x0E` | `SUBCPU` | read-only panel sub-CPU flash read (<= 128 bytes) |
| `0x0F` | `PANEL` | passive channel-4 panel-input listener (start/stop/drain/clear/status) |

`SPIFLASH`/`NOR`/`SUBCPU` are strictly read-only. `SUBCPU` switches channel 4 to
the panel sub-CPU bootloader and leaves it there until the next power cycle;
`PANEL` is the separate runtime listener and does not reset or transmit.

### Panel-input monitor

`PANEL` reports the panel sub-CPU's runtime frames on channel 4: `80 <id> <state>`
buttons, `92 <id> <delta+0x40>` relative encoders, `90`/`91 <id> <value>`
absolute 8-bit controls, `A0..A3` pressure-pad streams, and `fc`/`fe` one-byte
heartbeats. The host CLI can decode drained bytes into named events with
`panel drain --decode`.

The consolidated control-ID map and frame classes are in the
[Panel input map](../analysis/internals/panel-input-map.md); the link setup and
sub-CPU event loop are in [Sub-CPU](../analysis/internals/sub-cpu.md).

## Host CLI

The host client is [`src/cfw/host/usbdiag_host.py`](../../src/cfw/host/usbdiag_host.py).
Live commands require `mido`; it shares the machine-global lock with
`tr8s_monitor.py`, so the two clients serialise against a single unit.

```sh
python3 -I src/cfw/host/usbdiag_host.py ping
python3 -I src/cfw/host/usbdiag_host.py status
python3 -I src/cfw/host/usbdiag_host.py peek 0x60000000 16
python3 -I src/cfw/host/usbdiag_host.py spiflash 0x0 96
python3 -I src/cfw/host/usbdiag_host.py panel start
python3 -I src/cfw/host/usbdiag_host.py panel drain --decode
python3 -I src/cfw/host/usbdiag_host.py panel stop
```

`--help` lists all commands and options (`--port`, `--timeout`, `--force`,
`--decode`). `ports` lists USB-MIDI ports seen by `mido`. The offline protocol
mock test needs no device or MIDI backend:

```sh
python3 -I src/cfw/host/usbdiag_host.py selftest
```

## Build from source (optional)

Most users don't need this — download the released image above and flash it. Build from source
only if you're modifying `usbdiag` or developing a feature. It uses **no key, no crypto, and no
update-file template**:

```sh
python3 -I src/cfw/tools/build_standalone.py \
    src/cfw/builds/usbdiag/build.json
```

What the build does:

1. Compiles `src/cfw/runtime/crt0_standalone.s` plus the feature's C sources and
   links them flat at `0x60000000`.
2. Pads the payload to the stock App1 payload size (`0x26AFC0`, a target fact;
   the updater rejects an App1 member that is far smaller than stock).
3. Writes its own GNU tar
   ([`standalone_pack.py`](../../src/cfw/tools/standalone_pack.py)) containing
   one `App1_Main` member with our own metadata and a **control-word-0 plaintext
   header/trailer** (`crypto_ctrl = 0`), which the unit loads verbatim without
   the 3DES key. The trailer carries the recovery updater's required 16-byte
   `Roland RPG42_C0A` build-stamp prefix followed by our own build ID; no stock
   template, `INIT` preset member, or manufacturer payload/preset data is
   copied in. The updater accepts an App1-only tar and skips the optional
   `INIT` member when it is absent; see
   [Recovery updater](../analysis/internals/recovery-updater.md) for the
   member/prefix details.

The result is written to
`src/cfw/builds/usbdiag/images/usbdiag.bin` (with intermediates and
the log under its `build/` directory; all ignored by git), and its SHA-256 is
printed. You flash that file yourself. The build does not ship or embed any
Roland firmware, preset data, or key.

**Hardware-verified 2026-12-21:** the template-free single-member container
(`crypto_ctrl = 0`) flashed via the normal update path and booted; USB-MIDI
`PING`/`STATUS` and the read-only `SPIFLASH` read answered normally.

## How it is tested

`src/cfw/tests/test_usbdiag.py` runs the host client's offline protocol mock
test and, when an ARM cross-toolchain is available, builds `usbdiag` from source
against a synthetic update template and checks that the resulting container is a
valid plaintext control-word-0 image. It needs no Roland files and runs under
`make test-public`.

## Scope

This is a diagnostic/research image for your own hardware. The default build is
RAM-only and read-only with respect to persistent storage; the unsafe build is
an explicit opt-in for owners who accept the risk. Nothing here decrypts,
encrypts, or ships any Roland firmware, key, or method.
