---
title: On-chip peripheral blocks (MMIO)
summary: The 0x40000000 peripheral blocks the firmware touches, and which are chip-common across the BMC-family SoC — established by a presence census across four decrypted same-SoC app images rather than by single-image guessing.
status: draft
sources:
  - our own decrypted app images (addresses only); cross-product census across four BMC-family products
  - src/cfw/features/usbdiag/ (our own driver for the USB device controller)
parent: Internals
grand_parent: Analysis
nav_order: 18
---

# On-chip peripheral blocks (MMIO)

The ARM core reaches the SoC's on-chip peripherals through memory-mapped registers in the
**`0x40000000` window** (and a couple of core/debug windows elsewhere). This note records the
blocks the firmware actually drives and — importantly — **which of them are chip-level** rather
than specific to one product.

## How "chip-common" is established

A single image cannot tell a SoC peripheral apart from a product-specific one. Four **decrypted,
same-SoC app images** can: the TR-8S, the TR-6S, and two MC-family units all run the same BMC-family
processor and the same container/key, so their application images are directly comparable. The
method is a **base-use census** — for each candidate MMIO base, count where the image materialises
and dereferences it — run identically over all four images.

- A base that appears, with the **same access shape**, in **all four** images is a **chip-common**
  SoC peripheral. [observed]
- A base that appears in only one is **product-specific**. [observed]

The early-boot path registers these regions before use: a short **memory-region registration
sequence** (around image `0x600000b0`–`0x600000e8`) materialises the block bases, and it is the
**same sequence across all four images**. [observed]

## Chip-common blocks

A census over the whole `0x40000000`–`0x401FFFFF` window finds roughly **nineteen** bases that are
materialised and used in all four images. The well-evidenced ones:

| base | access shape (all four images) | functional guess |
|---|---|---|
| `0x40001000` | `+0x00`, `+0x20`/`+0x24`/`+0x28`/`+0x2c` | **DMA controller (DMAC0)** — *inferred* (shape fits; a sibling names it so) |
| `0x4003E000` | status `+0x60`, ack via `+0x40`; drives **IRQ 17**; boot-configured from an 18-entry table | **sample preview timing** — *observed* (see below) |
| `0x40054000` | strap `+0x28` in all four (`+0x00` only on the TR-8S) | clock / strap block — *inferred* |
| `0x40062000` | a rich register file, `+0x00..+0x70` and `+0xf0..+0x14c`, identical in all four | **USB device controller** — *observed* ([details below](#the-usb-device-controller-at-0x40062000)) |
| `0x40068000`–`0x4006C000` | a boot-zeroed buffer bank in two halves; four slots are latched into `0x200006A4`/`+8` and pended as **IRQ 87–90** | per-channel **streaming-buffer RAM** — *observed* (feeds the bridge below) |
| `0x40080000` | base + per-channel sub-ports `+0x400`/`500`/`600`/`700`/`810` | **USB bridge** — *inferred* (a sibling names this block `g_dwUsbBridgeBlk`); it gates the endpoint interrupts and is set up for USB audio — *observed* ([details below](#the-usb-bridge-at-0x40080000)) |
| `0x40105000` | `+0x80`/`+0x84` command/data | hardware **CRC-32** engine — *inferred* (the image path builds no software CRC table) |
| `0x41100000` | an address / data / status trio: set a word address, trigger, poll a busy flag, read a 16-bit word | **external NOR flash controller** — *observed* (reads the ~64 MiB PCM sample/wave store a word at a time; the flash is not flat-mapped, so this controller is the only way in — see the [memory map](../../concepts/memory-map.md)) |

Several more bases are chip-common but touched only lightly (`0x40050000` reads
`+0x00`/`+0x04`/`+0x10`, and `+0x0C` for USB cable detection; `0x40051000` a single `+0x54` store;
`0x40055000` likewise) and are not yet identified. The access **shape** is the
observed part; the **functional guess** is inference, marked as such. Naming a block for certain needs a datasheet or a chip marking, which we do not have.

A census caveat worth stating: a raw address scan over this window also flags pages that are really
**float constants** (`0x40400000` = 3.0f, `0x41200000` = 10.0f, and similar), not peripherals; those
are filtered out. And a *single-image* census can misclassify — an early pass called `0x40068000`
product-specific, but a direct presence check finds it referenced in all four images, so it is
chip-common after all. Presence-across-all-four is the reliable signal; a block seen in only one
image is reported here only when the single-image evidence is itself strong.

## The `0x4003E000` block in a little more detail

`0x4003E000` is configured **once, from boot init**: a single setter is called from the boot
initialiser, and it programs the block from a small fixed **configuration table** (eighteen
eight-byte entries) held in the image. Its status register at `0x4003E060` is what raises **IRQ 17**.
[observed]

It paces the **sample preview**. Its setup (`0x60002F2A`) installs the IRQ 17 handler and creates the
`PrevSd` task. On each interrupt the handler (`0x60002A74`) has a refill routine, such as `0x60002A92`
for stereo, copy the next 16 frames from a ring buffer into one of two output buffers at `0x411A0000`.
When half the ring has been used, it wakes `PrevSd` to load more. [observed] What Roland calls the
engine is not known.

## The USB device controller at `0x40062000`

This block is the controller behind the USB-B socket. The [`usbdiag`](../../guides/usbdiag.md)
firmware drives it directly to appear as a USB-MIDI device, and the stock v3.00 driver uses the same
registers. [observed] Offsets are from `0x40062000`; `n` is the endpoint number.

| Offset | Purpose |
|---|---|
| `+0x00` | control; bit 3 resets the controller |
| `+0x04` | configuration; bit 5 holds the D+ pull-up off (detached), bits 24–31 mask the events in `+0x08` |
| `+0x08` | events: bit 30 configuration set, 29 bus reset, 28 speed known, 27 SETUP received, 26 start of frame. Writing 0 to a bit clears it. Bits 16–17 give the speed (1 = full speed) |
| `+0x70 + 8n` | length received on endpoint `n` |
| `+0x100 + 8n`, `+0x104 + 8n` | endpoint control and status |
| `+0x17C` | the interface settings the computer has chosen |
| `+0x180 + 4n` | FIFO for data to the computer |
| `+0x1C0 + 4n` | FIFO for data from the computer |
| `+0x200…` | endpoint table: number (bits 0–3), direction (4), type (5–6), configuration (7–10), interface (11–14), setting (15–18), packet size (19 and up) |

- **Interrupts.** The controller raises **IRQ 20** (handler `0x600476CA`). Endpoint `n` has its own
  interrupt, `0x68 + n`; endpoints 3 and 4 are IRQ 107 and 108. All are installed at `0x60046C08`.
  [observed]
- **Some requests never reach the firmware.** The only standard request the stock driver answers is
  GET_DESCRIPTOR (`0x60046AE8`). It reads the chosen interface settings back from `+0x17C`
  (`0x60047B9E`). The controller therefore appears to handle SET_ADDRESS, SET_CONFIGURATION and
  SET_INTERFACE itself. [inferred]
- **Cable detection.** Bit 2 of `0x4005000C` is low when the socket has power (`0x6005949A`).
  [observed; that it is the USB power line is inferred]

## The USB bridge at `0x40080000`

- `+0x340` lets an endpoint raise its interrupt, and `+0x344` holds the ones waiting. Endpoint `n`
  is bit `n − 1` in both (`0x60047CAC`–`0x60047D0E`, for endpoints 3 to 10). [observed] A driver that
  uses endpoint interrupts probably has to set these as well as the controller's own registers;
  `usbdiag` polls instead. [inferred]
- v3.00 also sets this block up when the computer chooses a USB audio setting. [observed] How the
  audio then moves between USB and the DSPs is unknown.
- No USB host function has been identified here, so this page no longer calls it a host controller.

The registers `usbdiag` uses are confirmed on a unit. The interrupt numbers, cable detection and
bridge registers are not.

## The audio clock and the light driver

Both come from [The Construct OS](https://lihuelsosa.com/construct/) 1.6.2, a community firmware released for real TR-8S
units. *Observed* here means that it depends on it; we haven't measured either on a unit ourselves.

- **Audio clock.** Construct writes `0x25800001` to `0x40026018`, then waits for bit 0 of `0x4002601C`, trying up to
  40,000 times. It makes no sound if the bit never comes. [observed] v3.00 doesn't seem to do this, so the boot loader has
  probably started the clock before it runs. [inferred] What the other bits written mean is unknown.
- **Light driver.** The panel's LEDs hang on an I²C chip on serial channel 0 (`0x40021000`), written at address `0xA0` and
  read at `0xA1`. Writing `0xC5` to its register `0xFE` unlocks the page register `0xFD` for one write. `0xFE` then reads
  `0xC5` while unlocked and 0 afterwards. Construct checks both at the start, and leaves the lights off if either is
  wrong. [observed] v3.00 wasn't seen to read the chip.

## Known / inferred / unknown

- **Known (observed):** about nineteen `0x40000000`-window bases are chip-common — materialised and
  used, with matching access shape, in all four BMC-family images; the boot memory-region
  registration sequence is identical across them. `0x40068000`–`0x4006C000` is a boot-zeroed buffer
  bank whose four slots drive IRQ 87–90; `0x4003E000` is boot-configured from an eighteen-entry table
  and its `+0x60` status drives IRQ 17, which refills the sample preview; `0x40105000` is driven as a
  hardware CRC block; `0x40062000` is the USB device controller, raising IRQ 20, and `0x40080000`
  gates its endpoint interrupts; `0x41100000` is the external-NOR controller, confirmed by driving it
  a word at a time and reading back the sample/wave store.
- **Inferred:** the functional roles — DMA controller (`0x40001000`), clock/strap (`0x40054000`),
  the USB bridge (`0x40080000`), the CRC engine (`0x40105000`). These are
  shape-based guesses, some leaning on sibling-firmware names, not confirmed identities.
- **Unknown:** the function of the lightly-touched chip-common bases (`0x40050000`, `0x40051000`,
  `0x40055000`, and others); and the role of the `0x40080000` channels, including how USB audio
  passes through it.

See also: [Memory map overview](../../concepts/memory-map.md) (where these windows sit) and
[Interrupt dispatch](interrupt-dispatch.md) (how a block like `0x4003E000` reaches its handler).
