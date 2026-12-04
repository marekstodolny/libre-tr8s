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

| base | sub-ports seen | how we see it | functional guess |
|---|---|---|---|
| `0x40054000` | — | exactly one materialised reference per image, all four | clock divider / lock block — *inferred* |
| `0x40080000` | `0x40080400`/`500`/`600`/`700`, `0x40080810` | all four images dereference the base and the same sub-ports | a multi-channel controller — *inferred* |
| `0x4003E000` | status at `0x4003E060` | handler and setter reproduced **instruction-for-instruction** across the product pair; drives **IRQ 17** | *unknown* — no naming evidence (see below) |
| `0x40105000` | — | driven as a block with a command/data shape | hardware **CRC-32** engine — *inferred* (the firmware builds no software CRC table at runtime for the image path) |

The access **shape** (which offsets are read vs written, the IRQ tie) is the observed part; the
**functional guess** in the last column is inference and is marked as such. Naming a block for
certain needs a datasheet or a chip marking, which we do not have.

## The `0x4003E000` block in a little more detail

`0x4003E000` is configured **once, from boot init**: a single setter is called from the boot
initialiser, and it programs the block from a small fixed **configuration table** (eighteen
eight-byte entries) held in the image. Its status register at `0x4003E060` is what raises **IRQ 17**.
[observed] No string, and no DSP/register-name table entry, attaches to `0x4003E000` anywhere in the
image, so we cannot yet say what engine it is. [observed → the identity is **unknown**]

## Known / inferred / unknown

- **Known (observed):** `0x40054000`, `0x40080000` (+ the listed sub-ports) and `0x4003E000` are
  **chip-common** — present with the same access shape in all four BMC-family images; the boot
  memory-region registration sequence is identical across them; `0x4003E000` is boot-configured from
  an eighteen-entry table and its `+0x60` status drives IRQ 17; `0x40105000` is driven as a
  hardware CRC block.
- **Inferred:** the functional roles (clock block, multi-channel controller, CRC engine) — these are
  shape-based guesses, not confirmed identities.
- **Unknown:** what engine `0x4003E000` actually is; the precise function of the `0x40080000`
  channels; whether other `0x40000000` blocks touched more rarely are chip-common or product-specific.

See also: [Memory map overview](../../concepts/memory-map.md) (where these windows sit) and
[Interrupt dispatch](interrupt-dispatch.md) (how a block like `0x4003E000` reaches its handler).
