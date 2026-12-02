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
- **Clean binary diffs** — `.bsdiff` / `.xdelta` patches, or offset → `old_byte` → `new_byte`
  tables that carry **only the change**, not blocks of the original code. A patch describes what
  *we* change; it must not reconstitute Roland's firmware.
- **Clean-room documentation** — descriptions of the update-file structure, the memory map, the
  record/container layouts, and the MIDI/SysEx protocol, **written in our own words**. Short
  illustrative snippets as evidence are fine; wholesale dumps are not (see below).
- **OSS-derived components** — if the device ships GPL/LGPL/MIT code, modified copies **under
  their original licenses**, with notices intact.

## ❌ MUST NOT be published here (DMCA / takedown red flags)

- **Roland firmware files** — `.bin` / `.upd` / update images, **original or patched**. Never,
  not even "ready to flash." (This is why `.gitignore` blocks them mechanically.)
- **Decompiler / disassembler output** — Ghidra or IDA dumps: pasted pseudocode, large blocks of
  the firmware's disassembly, `FUN_…` / `DAT_…` listings. Not in files, not in code comments, not
  in issues. Describe behaviour; don't paste the manufacturer's code.
- **Sound samples and DSP algorithms** — PCM / WAV assets and the synthesis microcode are
  copyrighted independently of the code. Out.
- **Manufacturer cryptographic keys / protection circumvention** — private keys, or material
  whose purpose is to bypass signing/encryption/DRM. Circumventing technical protection measures
  is governed by Art. 6 of Directive 2001/29/EC and is treated **more strictly** than code
  copyright. Out.

## ⚠️ Gray zone — handle with care

- **Decompile-for-interoperability ≠ publish-the-decompilation.** EU law lets you decompile to
  achieve interoperability, but forbids passing that decompiled code to others beyond what's
  necessary. Our public artifacts are therefore *our-own-words* docs and *clean* diffs — not the
  firmware's C/asm.
- **Addresses and tiny snippets** in notes are evidence, not redistribution; keep them minimal.
  A long verbatim run of the firmware's instructions is a redistribution — keep those in private,
  un-committed working notes, not in the published repo.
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
