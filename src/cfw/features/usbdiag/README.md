# usbdiag — standalone 100%-own USB-MIDI diagnostic firmware

`usbdiag` is a bare-metal standalone image at `0x60000000` (entry `_reset`) with
no Roland kernel, app or USB stack. It is built from the proven `hello-lcd`
board bring-up (rails, PFC snapshot, ch7 serial, ST7036 LCD) and adds our own
minimal class-compliant USB-MIDI device stack for the BMC USB controller at
`0x40062000`, plus a small generic diagnostic protocol over USB-MIDI SysEx.

- USB identity: VID `0x1209` / PID `0x0001` (placeholder), manufacturer
  `libre-tr8s`, product `usbdiag 0.6`; full-speed/high-speed descriptors built
  from the public USB MIDI 1.0 class specification.
- Endpoints: bulk OUT EP3, bulk IN EP4, one embedded MIDI cable (cable 0).
- LCD: boot splash `libre-tr8s` / `usbdiag 0.6 cfw`, then status line
  `usb init...`, `usb wait...`, `usb-midi ok`; can be overwritten via the LCD
  command.
- Build: `python3 -I src/cfw/tools/build_standalone.py src/cfw/builds/usbdiag-v3.00/build.json`
  (template-free GNU tar with one `App1_Main` member; keyless plaintext
  `crypto_ctrl=0`, payload padded to the stock App1 size; our own metadata, no
  stock template/INIT data).
- Host CLI: `src/cfw/host/usbdiag_host.py` (Python, uses `mido` for live
  USB-MIDI; includes an offline `selftest` against a protocol mock).

## Safety / persistent-storage warning

The **default build is deliberately RAM-only** and cannot write persistent
storage:

- `POKE` is restricted to SDRAM scratch (`>= 0x60010000`) and SRAM.
- `MMIO POKE` and `CALL`/uploaded code are **compiled out** unless the firmware
  is built with `USBDIAG_ENABLE_UNSAFE=1` (e.g. add
  `"defines": ["USBDIAG_ENABLE_UNSAFE=1"]` to `build.json`).
- `PEEK`, `DMA`/`DMA2`, `STATUS`, `CPUINFO`, `LCD`/`LCDRAW`, `REATTACH`, and
  the read-only persistent-store dumps `SPIFLASH`/`NOR`/`SUBCPU` are read-only
  or volatile-panel/USB operations. `SPIFLASH`/`NOR`/`SUBCPU` contain no
  erase/program/write-enable opcodes and use bounded polls. The mask boot ROM
  at `0x01200000` is hardware read-only; DMA only reads its 16 KB window.

**Do not enable `USBDIAG_ENABLE_UNSAFE=1` casually.** It exposes:

- `POKE` into MMIO `0x40000000..0x40060000`, which includes the boot SPI
  flash controller engine/wrapper (`0x40004000` / `0x40010000`) and the SDHI
  SD-card controller region (`0x40005000` area), plus clocks/pins/DMAC.
- `CALL` (0x03) / arbitrary uploaded Thumb code running privileged on CPU0,
  which can reach any MMIO, the NOR flash window at `0x10000000`, flash/SD
  controllers, and SCB/MPU registers.

Either can erase or corrupt boot flash, the NOR sample store, or an SD card,
and can hang peripherals. The compiler emits a `#warning` in an unsafe build,
and the source carries the same warning at the top of `src/main.c` and in the
memory gates.

## Wire protocol

USB-MIDI event packets carry 3 MIDI/SysEx bytes per event (CIN `0x4` body,
`0x5`/`0x6`/`0x7` final 1/2/3 bytes, cable 0). The SysEx frame itself uses a
bare standalone envelope:

```
request:  F0 7D <cmd> <payload...> F7
reply:    F0 7D <cmd> <payload...> F7
NAK:      F0 7D 7E F7
```

Exception: PING follows the existing monitor convention and has no separate
`cmd` byte after `7D`; its reply is `F0 7D <ver_hi_nibble><ver...> F7` (7
bytes). For protocol version `0x0503` that is `F0 7D 00 05 00 00 F7`, which
still matches `cmd == 0x00`.

Binary fields are nibble-encoded: every byte becomes two 7-bit-safe bytes
`(b >> 4, b & 0x0F)`. All multi-byte integers are big-endian.

The firmware also still accepts the legacy DT1-wrapped request envelope used by
`src/cfw/host/tr8s_monitor.py`:

```
F0 41 10 00 00 00 45 12 7D <cmd> 00 00 <payload> <checksum> F7
```

so the old monitor client keeps working for `ping`, `peek`, legacy `dma` and
(now) `poke`. New commands are available in both envelopes; the new host CLI
always sends the bare envelope.

### Commands (protocol version `0x0503`)

| cmd | name | request payload | reply payload |
|-----|------|-----------------|---------------|
| `0x00` | `PING` | none | 4 version nibbles (no cmd byte, see above) |
| `0x01` | `PEEK` | `nib(addr:4)` + `nib(len:2)` | `nib(data)`; `len` 0..128 |
| `0x02` | `POKE` | `nib(addr:4)` + `nib(data)` | `nib(count:2)` (1..64 bytes) |
| `0x03` | `CALL` | `nib(addr:4)` + 4x `nib(arg:4)` | `nib(ret:4)`; **UNSAFE build only**, default NAK; addr in SDRAM >= `0x60010000` or SRAM |
| `0x04` | `DMA` | `nib(src:4)` | `nib(status:1)` + `nib(64 bytes)` (legacy) |
| `0x05` | `STATUS` | none | `nib(16-byte status record)` |
| `0x06` | `LCD` | `row` (`0`/`1`) + up to 16 printable ASCII | `row` |
| `0x07` | `REATTACH` | none | none; reply is sent before D+ detach/re-attach |
| `0x08` | `DMA2` | `nib(src:4)` + `nib(len:2)` | `nib(status:1)` + `nib(len:1)` + `nib(data)` |
| `0x0A` | `LCDRAW` | `nib((rs,byte) pairs)` (rs 0=cmd/1=data, 1..32 pairs) | `count` byte |
| `0x0B` | `CPUINFO` | none | `nib(16 x u32 BE)` SCB/mode/stack/control snapshot |
| `0x0C` | `SPIFLASH` | `nib(offset:4)` + `nib(len:2)` | `nib(status:1)` + `nib(data)`; read-only boot SPI flash, `len` 1..128 |
| `0x0D` | `NOR` | `nib(offset:4)` + `nib(len:2)` | `nib(status:1)` + `nib(data)`; read-only external NOR, `len` 1..128 |
| `0x0E` | `SUBCPU` | `nib(offset:4)` + `nib(len:2)` | `nib(status:1)` + `nib(data)`; read-only panel sub-CPU flash, `len` 1..128 |
| `0x0F` | `PANEL` | `subcmd` (`0` start, `1` stop, `2` drain, `3` clear, `4` status) | `nib(status:1)` + `nib(count:2)` + `nib(data)`; passive channel-4 panel RX listener |

`DMA2` reads `len` bytes (1..64) from the mask boot ROM via a single 64-byte
DMAC1 burst and returns only the requested prefix. `status` is `1` when the DMA
completed and `0` on timeout; on timeout the returned bytes are stale bounce
contents, not the requested memory. `DMA` (legacy) always returns 64 bytes with
the same status convention.

#### Read-only persistent-store dumps (`0x0C`–`0x0E`)

These commands exist in the **default safe build** and only ever read; there is
no erase, program, write-enable or write path in the firmware for any of them.

- `SPIFLASH` (boot SPI flash, 24-bit offset `0x000000..0xFFFFFF`): drives the
  SFC0 byte engine at `0x40004000` with the single-line `0x0B` fast-read PIO
  sequence used by the stock read wrapper (header 5 bytes + data, FIFO
  echo discarded, TX fed with zeros). It never sends erase/program/write.
- `NOR` (external 64 MiB sample NOR, offset `0x0000000..0x3FFFFFF`): first
  performs our own one-time system-block init (`0x41100000` enable/config
  sequence plus the `0x40026000` clock/run pulse), then uses the proven
  indirect x16 read port at `0x411000E0` / `0x411000E8` (latch address, write
  0 to trigger, poll bit31 busy, take low 16 bits), handling arbitrary byte
  offsets. It never writes CFI command/program/erase values.
- `SUBCPU` (panel sub-CPU flash, offset relative to its `0x08000000`):
  initialises serial channel 4 and resets/selects the simple panel link with
  the stock `0x40026218` bits 25/24 pulse, then speaks only the STM32 ROM
  bootloader sync (`0x7F`) and Read Memory command (`0x11`/`0xEE`, address +
  XOR, length pair). It deliberately **never** sends readout-unprotect `0x92`
  (mass erase), erase `0x43` or write `0x31`. The first `SUBCPU` request
  blocks ~0.5 s while the panel bootloader syncs; the host CLI raises its
  timeout to 5 s for that command. The panel link stays in bootloader until
  the next power cycle.
- Reply `status` is `0` on success; non-zero means a bounded poll timed out or
  the bootloader refused/nacked (the returned bytes are then placeholder
  `0xFF`/partial data). Bad length or out-of-range offset is `NAK`.

#### Passive panel-input monitor (`0x0F PANEL`)

`PANEL` is a safe, strictly read-only listener for the panel sub-CPU's runtime
frames on serial channel 4 (`0x40022000`). It is off by default and keeps a
bounded 128-byte RAM capture ring (plus an overflow flag).

- `start` (subcmd `0`): if not yet initialized, sets up the channel-4 runtime
  panel link with the stock runtime descriptor (`+0x04 = 0x0000`, distinct
  from the `+0x04 = 0x0010` STM32 updater descriptor used by `SUBCPU`), the
  stock pinmux (`0x40026558=0`, `0x40026A30=6`, `0x4002655C=0x806`), and
  channel registers (`+0x00=0xFFFF8000`, `+0x14=0x0C`, `+0x14=0x0803`,
  `+0x18=0x2000`, `+0x04=0`, `+0x0C=0x030C`, `+0x00=0xB301`). It **does not**
  touch the `0x40026218` reset/select lines and never transmits on channel 4.
  Then it drains stale bytes and starts capture.
- `stop` (1): stop capturing; the already-captured bytes stay available.
- `drain` (2): return the captured bytes and clear the RAM ring.
- `clear` (3): drop captured bytes without returning them.
- `status` (4): return status and current bytes without clearing.

Reply layout: `nib(status)` + `nib(count:2 BE)` + `nib(data[count])`. Status
bits are `0x01` capturing, `0x02` ring overflow, `0x04` link initialized.
While capturing, the main loop applies the same channel status/RX
acknowledgement as the stock serial RX ISR (`+0x04 |= 0x8000`,
`+0x14 |= 8`, then `+0x14 |= 2`) before draining `+0x08` while the high byte of
`+0x18` is non-zero. Without that ack the receiver delivers only the first
byte; with it the capture continuously receives the sub-CPU's `fc`/`fe`
heartbeats and input frames.

Decoded runtime frames observed so far (see `docs/analysis/internals/sub-cpu.md`):

- `80 <button_id> <state>`: button press/release (`state` 1/0); ENTER is
  `0x2f`.
- `92 <encoder_id> <delta+0x40>`: relative encoder delta (offset `0x40` =
  zero); VALUE encoder is id `0x00`.
- `90 <id> <value>` / `91 <id> <value-0x80>`: absolute 8-bit control value
  split across two status bytes (low half 0x00..0x7F, high half 0x80..0xFF);
  SHUFFLE potentiometer is id `0x32`.
- `fc` and `fe` on their own are 1-byte heartbeat/status bytes, not controls.

The full control-ID map and frame classes are documented in the
[panel input map](../../../../docs/analysis/internals/panel-input-map.md); the host CLI can also decode
captured frames directly with `panel <subcmd> --decode`.

Using `SUBCPU` switches the same channel back to the bootloader updater
configuration; it stops `PANEL` capture and resets the panel sub-CPU into its
bootloader until the next power cycle.

#### Memory/safety gates (enforced on the device)

- `PEEK` readable regions:
  - SDRAM `0x60000000..0x61000000`
  - MMIO `0x40000000..0x40060000`
  - TCM `0x01000000..0x01050000`
  - SRAM `0x20000000..0x200C0000`
  - CORE1 image `0x01100000..0x01180000` (full 512 KiB dumped range)
  - DSP aperture `0x41000000..0x42000000`
- `POKE` writable regions:
  - SDRAM `0x60010000..0x61000000` (below `0x60010000` is the running image)
  - SRAM `0x20000000..0x200C0000`
  - MMIO `0x40000000..0x40060000` **only when built with `USBDIAG_ENABLE_UNSAFE=1`** (persistent-storage controllers live in this window)
- `POKE` never writes TCM, CORE1 or the DSP aperture. The host CLI additionally
  refuses `PEEK`/`POKE` in register/device space unless `--force` is given.
  Writing MMIO can hang peripherals or the USB link; recovery is power-cycle /
  update mode, not software.
- `DMA`/`DMA2` source must be 4-byte aligned and inside the 16 KB mask boot
  ROM `0x01200000..0x01204000`; the fixed 64-byte read window must fit fully
  within that range (`src <= 0x01203FC0`). Outside -> `NAK`. Note that the
  hardware DMA returns misaligned/near-end reads as zeros or timeout, which is
  why the gate enforces alignment and the full window.
- Request length, command and nibble encodings are validated before any
  read/write/execute action; malformed requests get `NAK`.

#### `STATUS` record (16 bytes)

| offset | size | field |
|--------|------|-------|
| 0 | 2 | protocol version (`0x0503`) |
| 2 | 1 | flags: bit0 configured, bit1 high-speed |
| 3 | 1 | last DMA status (`0` timeout, `1` ok) |
| 4 | 4 | last DMA source address |
| 8 | 2 | last DMA requested length |
| 10 | 2 | received frames counter |
| 12 | 2 | transmitted frames counter |
| 14 | 2 | completed re-attach count |

#### Physical power switch

`usbdiag` polls the rear power switch on GPIO `0x4002620C` bit 9 (1 = OFF;
configured as input by the PFC replay). After 500 ms of continuous OFF it
mirrors stock shutdown: LCD shows `Bye.` for ~500 ms, USB D+ detaches, the
audio/path pin (`0x40026228` bit 2 / pinmux `0x40026668`) is cleared, and the
power-cut latch (`0x40026208` bit 13, active low) is cleared together with
`0x400264A0/0x400264A4 = 0x800`. The unit then powers off until the power
cable / switch is cycled ON.

#### `CALL` / `LCDRAW` / `CPUINFO`

- `CALL` accepts a Thumb function pointer in SDRAM scratch (`0x60010000..0x61000000`)
  or SRAM (`0x20000000..0x200C0000`), calls it with `r0..r3` and returns `r0`.
  Upload code with `POKE`/`run`; code shares CPU0 with the USB loop and must return.
- `LCDRAW` carries `(rs, byte)` pairs nibble-encoded as 7-bit-safe SysEx bytes
  (rs 0 = ST7036 command, rs 1 = data), allowing CGRAM glyphs/contrast/display
  commands. The legacy monitor's `CALL` frame works unchanged.
- `CPUINFO` snapshots SCB registers (CPUID, ICSR, VTOR, AIRCR, SCR, CCR,
  SHCSR, CFSR/HFSR/DFSR, MMFAR/BFAR raw), MSP/PSP, CONTROL/PRIMASK/FAULTMASK/
  BASEPRI, SYST_CSR. MMFAR/BFAR read back as their own addresses on this core
  (treat as raw).

#### `REATTACH`

The firmware acknowledges the command, waits ~55 ms so the reply reaches the
host, pulses the USB `CFG` bit `0x20` (D+ detach for ~110 ms, then re-attach),
resets its configured state and shows `usb reattach...` / `usb wait...` on the
LCD. The host then sees a disconnect/reconnect and the device re-enumerates
with the same descriptors. Re-run `ping` after a few seconds.

## Host CLI

```
python3 -I src/cfw/host/usbdiag_host.py <command> [args]
```

Live commands use `mido`; the script's interpreter must have `mido` installed
(for example a Python virtual environment with `mido`). It takes the same
machine-global lock as `tr8s_monitor.py`, so both clients serialise against the
single unit.

Examples:

```sh
PY=python3   # use an interpreter that has mido installed
$PY -I src/cfw/host/usbdiag_host.py ping
$PY -I src/cfw/host/usbdiag_host.py status
$PY -I src/cfw/host/usbdiag_host.py peek 0x60000000 16
$PY -I src/cfw/host/usbdiag_host.py dump 0x60000000 64
$PY -I src/cfw/host/usbdiag_host.py poke 0x60010000 deadbeef
$PY -I src/cfw/host/usbdiag_host.py dma 0x01200000 64
$PY -I src/cfw/host/usbdiag_host.py dmadump 0x01200000 0x01204000 /tmp/bootrom.bin
$PY -I src/cfw/host/usbdiag_host.py spiflash 0x0 96
$PY -I src/cfw/host/usbdiag_host.py spiflashdump 0x0 0x60000 /tmp/boot_sector0.bin
$PY -I src/cfw/host/usbdiag_host.py nor 0x0 64
$PY -I src/cfw/host/usbdiag_host.py nordump 0x0 0x4000000 /tmp/nor.bin
$PY -I src/cfw/host/usbdiag_host.py subcpu 0x0 64
$PY -I src/cfw/host/usbdiag_host.py panel start
$PY -I src/cfw/host/usbdiag_host.py panel drain --decode
$PY -I src/cfw/host/usbdiag_host.py subcpudump 0x0 0x10000 /tmp/subcpu_flash.bin
$PY -I src/cfw/host/usbdiag_host.py memdump 0x01100000 0x01180000 /tmp/core1.bin
$PY -I src/cfw/host/usbdiag_host.py lcd 1 "hello usbdiag"
$PY -I src/cfw/host/usbdiag_host.py reattach
$PY -I src/cfw/host/usbdiag_host.py poweroff
```

Offline checks (no device needed):

```sh
python3 -I src/cfw/host/usbdiag_host.py selftest
```

Supported options: `--port <substr>` (default `usbdiag`), `--timeout <sec>`
(default 1.0), `--force` (allow deliberate MMIO PEEK/POKE), plus `ports` and
`selftest` subcommands.

## Hardware verification summary

The 0.6 image has been exercised on hardware (TR-8S v3.00) for
(template-free single-member App1-only container flashed and booted
2026-12-21):

- USB enumeration at high speed as `usbdiag 0.6`, and the bare protocol command
  battery across `PING`, `PEEK`, `POKE`, `STATUS`, `LCD`, `REATTACH`, `DMA`/`DMA2`.
- The default RAM-only safety gate and host/device guardrails (over-cap,
  out-of-range, crossing-region and malformed requests NAK).
- `SPIFLASH` `0x0C`, `NOR` `0x0D` (including the system-block init) and `SUBCPU`
  `0x0E` read-only dumps: no erase, program or write-enable opcode exists on
  these paths.
- The passive panel listener `0x0F PANEL`: zero-overflow capture of clean
  `fc`/`fe` heartbeats and button/encoder/absolute/pressure-pad input frames;
  the complete control map is in the
  [panel input map](../../../../docs/analysis/internals/panel-input-map.md).
- The physical power-switch shutdown path.

Exact image hashes depend on the toolchain. No Roland firmware, preset data,
key, or decryption method is included in this repository.
