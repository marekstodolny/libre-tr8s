---
title: Sub-CPU
summary: "The small panel microcontroller: how its firmware travels inside the application image, how the main processor flashes it over a serial link, and what its peripherals say about its job."
status: draft
sources:
  - our static analysis of the v3.00 application image and of the embedded sub-CPU image
  - census of the sub-CPU image across all nine versions
parent: Internals
grand_parent: Analysis
nav_order: 11
---

# Sub-CPU

Besides the main ARM processor and the DSP side, the unit has a third, much smaller
microcontroller. Its firmware is not a separate file: it rides inside the application image and the
main processor installs it during an update. The addresses below are for v3.00 and are evidence
for where to look, not an invitation to patch.

## How the image is stored (observed)

The application image holds a flat block: a 32-bit size, twelve bytes of header, then an ordinary
Cortex-M image that starts with its vector table (initial stack pointer, then reset vector). The
size word sits 16 bytes before the vector table, which is also how the block can be found in any
version: look for a vector table whose reset vector points into the microcontroller's own flash
range.

| Property | Value |
|---|---|
| Load address in the microcontroller | start of its internal flash (`0x08000000`) |
| Size in v3.00 | 23,236 bytes (0x5AC4, the size the updater writes) |
| Language | C++ (the runtime's pure-virtual-call message is present) |
| Functions the analysis tool resolves | about 150 |

The size the updater writes (`0x5AC4`) equals the v3.00 block size, 23,236 bytes.

## Three builds in nine releases (observed)

Comparing the block across all nine versions finds exactly three distinct builds.

| Versions | Size (bytes) |
|---|---|
| 1.10 | 23,060 |
| 1.11, 1.13, 2.00, 2.01 | 23,076 |
| 2.03, 2.50, 2.51, 3.00 | 23,236 |

It changes at 1.11 and 2.03, and does not change at 2.00 (FM generator) or 3.00 (CR-78
instruments). **Inferred:** the big sound-engine releases did not need the sub-CPU, which fits a
role away from synthesis. See [Version history](../../concepts/version-history.md).

## How the main processor flashes it (observed)

The main processor drives the sub-CPU over one serial port. The frame shapes and the command bytes
match the standard serial bootloader that STM32-family parts ship in ROM, so the sub-CPU is
**inferred** to be an STM32 part and the main processor is acting as the host of that bootloader.

Frame shapes, all acknowledged one at a time:

```
command      cmd, then cmd XOR 0xFF
address      4 bytes big-endian, then the XOR of those 4 bytes
length pair  len-1, then (-len) & 0xFF
data         the bytes, then an XOR over (len-1) and the data
```

| Command | Complement | Purpose |
|---|---|---|
| `0x92` | `0x6D` | readout-unprotect handshake that opens an update |
| `0x43` | `0xBC` | erase, followed by a second phase with `0xFF` / `0x00` |
| `0x31` | `0xCE` | write a block |
| `0x11` | `0xEE` | read a block back |

Sequence: handshake, a first command, erase, write the image in 256-byte blocks starting at the
start of the sub-CPU's flash, then read every block back and compare. The on-screen log text
names the stages (erasing, writing, comparing, completed) and distinct errors for init, erase,
write and compare failures.

Two details worth knowing:

- Acknowledgement waits are bounded polls. A timeout shows up as "no ack" at the caller, not as a
  separate error code.
- The command names above come from the standard bootloader's published command set and from the
  device's own error strings, so they are **inferred**. The effect of the `0xFF` / `0x00` second
  erase phase was not established.

## What its peripherals say (inferred)

A census of peripheral base addresses referenced by the sub-CPU image finds:

| Peripheral | Present |
|---|---|
| clock control and flash interface | yes (setup only) |
| one serial port | yes: the link to the main processor |
| one general timer | yes |
| external-interrupt block | yes (edge-triggered inputs) |
| analog-to-digital converter, DAC, I2C, SPI | **none found** |
| audio peripheral | none |

**Inferred role: panel switch scanner.** Edge-triggered digital inputs plus a timer for scanning
or debouncing, reporting to the main processor over the serial link, fits buttons and encoders. It
does not read analog knob values and it is not part of the sound path. If knobs are analog, the main
processor or other hardware reads them.

## Limits

- This is a static census. A peripheral can be reached through a computed pointer, and general-
  purpose IO bases do not show up as literals at all, so absence of a peripheral is not proof it
  is unused.
- The role is inferred from the peripheral mix, not traced through a data path. See
  [Open questions](../open-questions.md).
- Nothing here describes how to modify or reflash the sub-CPU, and the project documents no such
  procedure.
