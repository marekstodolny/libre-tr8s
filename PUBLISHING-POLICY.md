# Publishing policy — what goes in this repo, and what never does

**Not legal advice.** This is the project's working rule set, distilled from an informational
analysis of Roland's EULA against EU law (Directive 2009/24/EC on software, Directive
2001/29/EC on technical protection measures, Rome I). For anything near the edge, consult an
IP lawyer. The goal is simple: **keep our own work cleanly separated from Roland's intellectual
property**, so the project stays lawful and can't be taken down by a valid infringement claim.

## The principle

In the EU, a lawful owner of software may **observe, study, test, and decompile** it for
maintenance, error-correction, and interoperability — those rights cannot be signed away by a
EULA, and clauses forbidding them are void. **But** that right does **not** include the right to
**redistribute the manufacturer's code or assets**, nor to hand decompiled code to third
parties beyond what interoperability strictly requires. So: we may analyse the firmware *you*
own and describe what we learn **in our own words**; we may **not** republish Roland's bytes,
disassembly, samples, or keys.

---

## ✅ MAY be published here

- **Our own tooling** — Python / C / Rust / shell written from scratch by us: update-container
  unpack/repack, CRC/SHA calculators, patch appliers, the emulator harness, format
  readers/writers, the SysEx utility.
- **Clean binary diffs** — `.bsdiff` / `.xdelta` / `.bps` patches, or offset → `old_byte` →
  `new_byte` tables that carry **only the change**, not blocks of the original code. A patch
  describes what *we* change; it must not reconstitute Roland's firmware, and it must embed **no
  decryption key**. Applying one requires the user to already own a genuine stock image.
  A published `.bps` carries a `NOTE.md` beside it stating what it changes, the base and result
  fingerprints, and that any source-origin bytes it unavoidably includes are **de-minimis**
  (functionally-dictated glue sharing one encryption block with a byte we changed) — never a
  reusable block of the manufacturer's code.
- **Clean-room documentation** — descriptions of the update-file structure, the memory map, the
  record/container layouts, and the MIDI/SysEx protocol, **written in our own words**. Short
  illustrative snippets as evidence are fine; wholesale dumps are not (see below).
- **Our own documentation images** — photos we took of our own unit, and screenshots of our own
  tools, kept under `docs/assets/`: e.g. our firmware's splash on the device, the emulator, or
  diagrams. A photo of the hardware is descriptive use of the product, not a copy of its software;
  no Roland firmware bytes, sound samples or UI assets belong in one. (The guard allows image
  types only under `docs/assets/`.)
- **Facts about the hardware** — addresses, offsets, struct/field layouts, register maps, and the
  **DSP's instruction set** (opcode/field encodings and what each instruction computes). These
  describe the *silicon*, like a datasheet; they are facts, not Roland's creative expression, and
  may be published in our own tables and code. Our toolkit's assembler/disassembler
  (`src/dsp/`) already carries the ISA it has measured. The line is **the instruction set, not the
  programs written in it** — see the matching ❌ item.
- **OSS-derived components** — if the device ships GPL/LGPL/MIT code, modified copies **under
  their original licenses**, with notices intact.

## ❌ MUST NOT be published here (DMCA / takedown red flags)

- **Roland firmware files** — `.bin` / `.upd` / update images, **original or patched**. Never,
  not even "ready to flash." (This is why `.gitignore` blocks them mechanically.)
- **Decompiler / disassembler output** — Ghidra or IDA dumps: pasted pseudocode, large blocks of
  the firmware's disassembly, `FUN_…` / `DAT_…` listings. Not in files, not in code comments, not
  in issues. Describe behaviour; don't paste the manufacturer's code.
- **Sound samples and Roland's own DSP programs** — PCM / WAV assets, and Roland's synthesis and
  effect **microcode as shipped** (the specific voice/effect programs in the firmware), are
  copyrighted expression, independent of the code. Out — the same as any firmware bytes. This is
  distinct from the **instruction set** those programs are written in: the ISA grammar and
  encodings are facts and MAY be published (see the ✅ list). Publish what the chip's instructions
  *are*; never dump Roland's actual programs verbatim.
- **Manufacturer cryptographic keys / protection circumvention** — private keys, or material
  whose purpose is to bypass signing/encryption/DRM. Circumventing technical protection measures
  is governed by Art. 6 of Directive 2001/29/EC and is treated **more strictly** than code
  copyright. Out.

## ⚠️ Gray zone — handle with care

- **Decompile-for-interoperability ≠ publish-the-decompilation.** EU law lets you decompile to
  achieve interoperability, but forbids passing that decompiled code to others beyond what's
  necessary. Our public artifacts are therefore *our-own-words* docs and *clean* diffs — not the
  firmware's C/asm.
- **Addresses, offsets and field layouts are facts** — publishable as evidence and in tooling (see
  the ✅ list), not something to ration. What crosses the line is a **long verbatim run of the
  firmware's own instructions or data** — Roland's actual program, reproduced — which is
  redistribution; keep those in private, un-committed working notes. The test is *facts about the
  code vs. a copy of the code*, not whether an address appears.
- **Byte patches** must be minimal. An offset/old/new table of a handful of bytes is a change
  description; dumping a large original region as "context" is republishing code.

## 🟢 The OSS opportunity

Before decompiling anything, check the TR-8S manual and Roland's support site for an **Open
Source Software Licenses** section. If the device uses GPL/LGPL components (Linux kernel, U-Boot,
BusyBox, …), Roland must make those sources available — you may obtain, modify, and **publish**
them under their own licenses. That is the one path where you can share real source legally.

## No warranty, no liability

Roland disclaims responsibility for bugs and for hardware damage. Flashing modified firmware
voids any remaining warranty and shifts all safety/compliance responsibility (CE/EMC) to you.
This project ships tools, not guarantees. **Bring your own firmware; use at your own risk.**

---

## How this is enforced

`.gitignore` blocks firmware and asset file types by construction. The **`publishing-guard`
skill** (`.claude/skills/publishing-guard/`) scans staged changes before every commit/merge and
**blocks** hard violations (firmware blobs, keys, samples, decompiler dumps) while flagging
gray-zone content for human review. Install its git hook so the check runs automatically:

```sh
.claude/skills/publishing-guard/install-hook.sh
```
