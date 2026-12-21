---
title: On-chip peripheral blocks (MMIO)
summary: The 0x40000000 peripheral blocks the firmware touches, and which are chip-common across the BMC-family SoC — established by a presence census across four decrypted same-SoC app images rather than by single-image guessing.
status: draft
sources:
  - our own decrypted app images (addresses only); cross-product census across four BMC-family products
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
| `0x4003E000` | status `+0x60`, ack via `+0x40`; drives **IRQ 17**; boot-configured from an 18-entry table | *unknown* engine — no naming evidence (see below) |
| `0x40054000` | strap `+0x28` in all four (`+0x00` only on the TR-8S) | clock / strap block — *inferred* |
| `0x40062000` | a rich register file, `+0x00..+0x70` and `+0xf0..+0x14c`, identical in all four | USB/IPC controller — *inferred* |
| `0x40068000`–`0x4006C000` | a boot-zeroed buffer bank in two halves; four slots are latched into `0x200006A4`/`+8` and pended as **IRQ 87–90** | per-channel **streaming-buffer RAM** — *observed* (feeds the bridge below) |
| `0x40080000` | base + per-channel sub-ports `+0x400`/`500`/`600`/`700`/`810` | **USB bridge / host controller** — *inferred* (a sibling names this block `g_dwUsbBridgeBlk`) |
| `0x40105000` | `+0x80`/`+0x84` command/data | hardware **CRC-32** engine — *inferred* (the image path builds no software CRC table) |
| `0x41100000` | an address / data / status trio: set a word address, trigger, poll a busy flag, read a 16-bit word | **external NOR flash controller** — *observed* (reads the ~64 MiB PCM sample/wave store a word at a time; the flash is not flat-mapped, so this controller is the only way in — see the [memory map](../../concepts/memory-map.md)) |

Several more bases are chip-common but touched only lightly (`0x40050000` reads `+0x00`/`+0x04`/`+0x10`;
`0x40051000` a single `+0x54` store; `0x40055000` likewise) and are not yet identified. The access
**shape** is the observed part; the **functional guess** is inference, marked as such. Naming a block
for certain needs a datasheet or a chip marking, which we do not have.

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
[observed] No string, and no DSP/register-name table entry, attaches to `0x4003E000` anywhere in the
image, so we cannot yet say what engine it is. [observed → the identity is **unknown**]

## Known / inferred / unknown

- **Known (observed):** about nineteen `0x40000000`-window bases are chip-common — materialised and
  used, with matching access shape, in all four BMC-family images; the boot memory-region
  registration sequence is identical across them. `0x40068000`–`0x4006C000` is a boot-zeroed buffer
  bank whose four slots drive IRQ 87–90; `0x4003E000` is boot-configured from an eighteen-entry table
  and its `+0x60` status drives IRQ 17; `0x40105000` is driven as a hardware CRC block;
  `0x41100000` is the external-NOR controller, confirmed by driving it a word at a time and
  reading back the sample/wave store.
- **Inferred:** the functional roles — DMA controller (`0x40001000`), clock/strap (`0x40054000`),
  USB/IPC (`0x40062000`), the USB bridge (`0x40080000`), the CRC engine (`0x40105000`). These are
  shape-based guesses, some leaning on sibling-firmware names, not confirmed identities.
- **Unknown:** what engine `0x4003E000` is; the function of the lightly-touched chip-common bases
  (`0x40050000`, `0x40051000`, `0x40055000`, and others); and the precise role of the `0x40080000`
  channels.

See also: [Memory map overview](../../concepts/memory-map.md) (where these windows sit) and
[Interrupt dispatch](interrupt-dispatch.md) (how a block like `0x4003E000` reaches its handler).
