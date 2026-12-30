---
title: Preset loading
summary: "How the running firmware finds the factory preset data, whether it reads the container header, and what is known about updates and user-modified kits."
status: draft
sources:
  - our static analysis of the v3.00 application image (section descriptor table and its consumers)
  - one observation on real hardware about a user kit surviving a normal update
parent: Internals
grand_parent: Analysis
nav_order: 13
---

# Preset loading

The factory presets live in the [init / parameter file](../formats/init-param.md), a plaintext
container shipped inside each update. This page records how the running application reaches that
data and what that says about the container's header and about updates.

## The section descriptor table (observed)

The application holds a five-entry table in its read-only data, seven 32-bit words per entry, right
after a pointer to the string `TR8S`. Each entry gives a tag, a size, a record count, a record
stride, and two pointers.

| Section | Size | Count | Stride | Data pointer |
|---|---:|---:|---:|---|
| `SYS ` | `0x2F0` | 1 | `0x2F0` | `0x603E6670` |
| `PTN ` | `0x2FDC00` | 128 | `0x5FB8` | `0x60429D60` |
| `KIT ` | `0x29000` | 128 | `0x520` | `0x603E69B4` |
| `TONE` | `0x9000` | 1024 | `0x24` | `0x60410914` |
| `PCMT` | `0x10000` | 1024 | `0x40` | `0x60419AA0` |

The sizes, counts and strides agree exactly with the decoded container. The data pointers are
absolute addresses **past the end of the application payload**. They are RAM: the banks follow the
application in SDRAM, and the stored copies are in the boot flash (see
[the import path](import-path.md)). The second pointer in four of the entries points into a different
address range, likely further RAM copies (**inferred**).

The application finds a section by tag: a small routine walks the five entries and compares each
entry's tag pointer with the requested four bytes through a runtime helper. It returns the entry
index, or an all-ones value if the tag is absent.

The preset accessor loads the `SYS`, `PTN`, `KIT` and `TONE` pointers together, and 916 literal
words across the image point into the preset ranges. So the application works on these RAM banks
directly.

## Does anything read the container header? (inferred: no)

Searches of the whole image for the container's base address and for the address of the
12-byte unit id at header offset `0x20` found **no references**. The only reference into the
header region is one literal pointing at the header's name field, used by a very small function.

**Inferred:** the running application addresses section data directly and does not parse the
header, so the unit id is very unlikely to be checked at load time. It may still be checked
by the updater, which is a separate program in the boot flash (see
[Recovery updater](recovery-updater.md)); that part is unknown. See
[init-param.md](../formats/init-param.md) for what the value is.

## Do updates overwrite user kits?

**Observed on hardware:** an update carrying content-identical factory preset data was installed
through the normal updater. Afterwards the unit still reported version 3.00 and the owner's own kit
in slot 1 kept its custom name, where the factory name for that slot is different. So a normal
update that carries factory preset data did not replace that user-visible kit.

Two explanations remain open:

- the updater skips slots the user has modified; or
- user data does not live in the factory preset area at all.

The kit-reload function added in v3.00 fits the second reading: the factory copy stays addressable
while the working kit is loaded elsewhere, which is what makes a "reload" possible. That is
**inferred**.

The updater is a separate program, so the merge policy cannot be settled from the application image.
A discriminating test would rename one factory kit in an update file and see whether the new name
appears, the old user name survives, or the update is rejected; the outcomes distinguish "factory
area written in place", "user slots preserved" and "preset container validated". That test has not
been run.

## Limits

The loader analysis is static. A pointer computed at run time would not show up as a literal, so
"no references to the header" is evidence, not proof.
