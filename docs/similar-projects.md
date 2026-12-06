---
title: Similar projects
summary: "Other public reverse-engineering projects on Roland's BMC/ESC2-family gear, ranked by how much they corroborate or unblock our TR-8S work — with what each offers, its licence, and how we use it."
status: draft
sources:
  - survey of public GitHub repositories and write-ups, December 2026
nav_order: 9
---

# Similar projects

The TR-8S is not an island. It sits in Roland's post-AIRA silicon generation — a family of boxes
built on the same custom main chip (variously called **ESC2** or **BMC**) and sharing the same
application-image shape (a `tar`-with-a-`.bin`-extension update carrying an `App1_Main` payload
that loads at `0x60000000`, a µT-Kernel module at `0x01000000`, and a Cortex-M panel sub-CPU). A
*separate* family, the AIRA Compacts (T-8, J-6, E-4), is built on a different **E4E** SoC and is
**not** our chip. Because the main family shares silicon and firmware structure, other people's
work on sibling units is some of our best corroboration — and a source of cheap leads.

## How we use them (read this first)

- **Corroboration, not authority.** Everything in another project is an *external claim*. We treat
  it as a hypothesis to **re-derive against our own image**, then cite our own evidence. External RE
  can be wrong, stale, or about a different board revision — and some of these write-ups contain
  AI-generated analysis sections that are explicitly unverified.
- **Clean-room and licences.** We never copy another project's code, text, or extracted firmware
  into this repository. Where a tool is worth having we **re-implement it from understanding**, and
  we mind the licence: MIT lets us reuse with attribution; MPL and others do not let us vendor code
  into a differently-licensed tree. See the repository's `PUBLISHING-POLICY.md`.
- **Where we are ahead.** On firmware *internals* (the container parser, the decrypted App1_Main,
  the boot copy, the kernel bring-up) we are further along than most sibling projects. On *physical
  hardware* (chip part numbers from teardown) they are ahead of us, because we work from the image,
  not the opened unit.

## Ranked

Ranked by current usefulness to this project: how directly it corroborates our findings or unblocks
an open thread.

### 1. cowbell + the TR-6S write-up — `ajmwagar` · MIT

- Repo: <https://github.com/ajmwagar/cowbell> · Blog: <https://github.com/ajmwagar/blog/blob/master/content/post/tr6s-part1.md>
- **Product / chip:** Roland **TR-6S** — the closest sibling to our unit, same main-chip family.
- **Why it ranks first:** same right-to-repair, clean-room, owner-only ethos as ours, and the TR-6S
  and TR-8S update images are closely related (large identical regions reported). It confirms the
  **panel MCU is an STM32G0 (Cortex-M0+)**, and reads legible board part numbers we cannot (SDRAM
  2× ESMT M12L128168A = 32 MB; NOR Infineon/Cypress S29GL512S10 = 64 MB). It independently reports
  the same container shape (`tar` → a `*_m0c0a_up.bin` encrypted main + a plaintext `init_param`)
  and the same header-integrity idea (a CRC-32 over the *decrypted* payload).
- **Offers us:** confirmed hardware parts; a second independent read of the container and integrity
  model; the MIT-licensed `tr-format` Rust library and the `fw-extract`/`fw-analyze` tool approach
  (unpacking the official Win/Mac installer, entropy/boundary scanning).
- **Maturity:** behind us on firmware internals (no decryption or boot-copy map yet), ahead on
  hardware identification. It keeps the chip ID openly unresolved (ESC2 vs BMC vs E4E), which is a
  healthy check against over-claiming an exact part number.

### 2. roland-plugout-reveng — `enorrmann` · MIT

- Repo: <https://github.com/enorrmann/roland-plugout-reveng>
- **Product / chip:** Roland plug-out synths on the BMC/ESC2 SoC.
- **Offers us:** the best public documentation of the **BMC SoC architecture and the DSP ISA** — a
  multi-volume suite covering the 16-bit VLIW DSP (multiple cores plus a master), container formats,
  and a bit-exact DSP emulator. This is the single richest resource for our "where does the DSP
  microcode live / what is its ISA" thread. MIT-licensed, so its ISA facts can be re-used with
  attribution.
- **Maturity:** deep on the DSP and SoC; a strong reference to check any candidate DSP blob against.

### 3. RolandRevEng — `oscairn`

- Repo: <https://github.com/oscairn/RolandRevEng>
- **Product / chip:** multi-model (Fantom, SH-4d, MC-101) — and it studies **TR-8S v3.00 directly**.
- **Offers us:** a cross-model view of the shared `App1_Main` header; a documented DSP program
  packet framing (greppable markers) we can test our artifacts against; and ciphertext-overlap
  comparisons across models. Because it touches our exact image, its claims are especially worth
  re-deriving on our bytes.

### 4. mc-101-re — `edco` · MPL-2.0

- Repo: <https://github.com/edco/mc-101-re>
- **Product / chip:** Roland **MC-101**, same BMC family, µT-Kernel.
- **Offers us:** the most complete sibling teardown of the **boot ROM, the CRT0 copy sequence, the
  flash/partition map**, and the hardware CRC/engine addresses — the MC-101's startup DMA-copies a
  vector table to `0x01000000` and a kernel to `0x01000400` and sets the stack to `0x01050800`,
  which matches our own reset-stub boot copy. **Licence is MPL-2.0**, so we read it for understanding
  and re-implement rather than vendor its code.
- **Note:** a deep automated read of this repo's crypto/boot-ROM detail can trip tooling safeguards;
  treat it as a careful manual reference.

### 5. tr8-re — `yo1frenchtoast`

- Repo: <https://github.com/yo1frenchtoast/tr8-re>
- **Product / chip:** the original **TR-8** (our unit's predecessor), with chips marked "Roland
  ESC2".
- **Offers us:** direct chip-marking evidence for the family SoC; an older, *unencrypted* container
  (raw flash image, per-module byte-sum, LZSS) that is a precedent for the integrity style; and a
  Ghidra + Unicorn boot/memory-map workflow. Confirms boot code at `0x01000000` and the app at
  `0x60000000`, matching our layout.

### 6. mc-107 — `edco`

- Repo: <https://github.com/edco/mc-107>
- **Product / chip:** a clean-room **µT-Kernel patch SDK** for the MC-101.
- **Offers us:** our best precedent for *safely modifying* one of these images — where free ITCM /
  SDRAM lives, how hooks are placed, symbol headers, and the build/package flow. Directly relevant
  to the modification goal once our analysis is solid.

### 7. mxplus — `karlsander`

- Repo: <https://github.com/karlsander/mxplus>
- **Product / chip:** Roland **MX-1**; main chip named from service documents.
- **Offers us:** a byte-for-byte container rebuild pipeline (raw flash + trailer + LZSS, byte-sum
  checked), a panel-CPU identification (STM32F100), and a service-document part-number lead for the
  ESC2. A good reference for updater-verification done with real emulation.

### 8. TR-8S-SysEx — `compuphonic`

- Repo: <https://github.com/compuphonic/TR-8S-SysEx>
- **Product / chip:** our unit's SysEx, from the AIRA web-updater's own scripts and MIDI captures.
- **Offers us:** a protocol-level cross-check — how the update is delivered over SysEx (utility
  addresses for the firmware and init-param writes), the on-wire device/model id, and the backup
  chunk ids and sizes. Its on-wire `00 00 00 45` model id was one side of the SysEx model-byte
  question, now resolved (two engines; the live one is table-driven in the TCM module — see
  [sysex.md](analysis/internals/sysex.md)).

## See also

- [How the image boots](concepts/boot.md) and [TCM module](analysis/internals/tcm-module.md) —
  where sibling CRT0 descriptions corroborate our boot copy.
- [Firmware image & encryption](concepts/firmware-image-and-encryption.md) — the container shape the
  family shares.
- [Open questions](analysis/open-questions.md) — the threads these projects most help with (chip
  identity, DSP location, integrity scheme).
