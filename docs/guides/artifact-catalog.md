---
title: Artifact catalog
summary: "A descriptive list of every file the project knows about: the firmware update files, USB drivers, the companion editor, the manuals, and the products derived from them, with what each is, where to get it and what uses it."
status: draft
sources:
  - artifacts/MANIFEST
  - the manufacturer's public support pages
parent: Guides
nav_order: 3
---

# Artifact catalog

[Bring your own files](bring-your-own-files.md) explains how the `artifacts/` folder works. This page
describes what is in the manifest. None of these files ship in the repository; you obtain them
yourself, and the manifest records a checksum for each so you can check you have the same bytes.
Sizes below are rounded and were measured on the files the project was developed against.

The manufacturer's download page for the unit is the source for everything below that is not a
manual: [the TR-8S updates and drivers page](https://www.roland.com/pl/support/by_product/tr-8s/updates_drivers). Older firmware versions
are no longer on that page; they are found by searching for the version's title (for example
"TR-8S System Program Ver.1.10").

## At a glance

| Group | Files | Needed for |
|---|---|---|
| [Firmware update files](#firmware-update-files) | 9 versions, v1.10 to v3.00 | the analysis, the update-container tool, the emulator |
| [Sibling-product updates](#sibling-product-update-files) | TR-6S, MC-101, MC-707 | cross-product comparison of the shared SoC |
| [USB drivers](#usb-drivers) | 4 macOS, 2 Windows archives | reference only |
| [Companion editor](#companion-editor) | TR Editor 2.0.0 for macOS | reference only |
| [Kernel reference package](#kernel-reference-package) | 1 TRON Forum package | comparing the firmware's kernel with the published source |
| [Manuals](#manuals) | owner's and reference manual | looking things up, and the markdown conversion |
| [Derived products](#derived-products) | 6 documents as markdown, 1 application image, 3 kernel items | the emulator, searching and citing |

Only one file is marked **essential**, the v3.00 update file. It is the version most of the
analysis and the emulator's address profile are written against, so the checker fails without it.
Everything else is optional: a missing optional file is a note, not a failure.

## Firmware update files

An update file is a single `TR8S_UP` file (about 3.5 to 4 MB) that the unit installs through the
manufacturer's update procedure. It is a tar-style container holding an encrypted application member and a
parameter member. How the container is laid out, and why this project says nothing further about
the encrypted member, is in [Firmware image and encryption](../concepts/firmware-image-and-encryption.md).
What changed in each version is in [Version history](../concepts/version-history.md).

| Id | Version | Released | Size | Notes |
|---|---|---|---|---|
| `tr8s_sys_v110` | 1.10 | Aug 2018 | 3.5 MB | the oldest version in the analysed set; the extension is upper case (`.BIN`) |
| `tr8s_sys_v111` | 1.11 | Dec 2018 | 3.5 MB | upper-case extension |
| `tr8s_sys_v113` | 1.13 | Sep 2019 | 3.5 MB | upper-case extension |
| `tr8s_sys_v200` | 2.00 | Aug 2020 | 3.8 MB | the large feature release, including the FM generator |
| `tr8s_sys_v201` | 2.01 | Jan 2021 | 3.8 MB | |
| `tr8s_sys_v203` | 2.03 | Sep 2021 | 3.8 MB | |
| `tr8s_sys_v250` | 2.50 | Aug 2022 | 3.9 MB | |
| `tr8s_sys_v251` | 2.51 | Oct 2022 | 3.9 MB | |
| `tr8s_sys_v300` | 3.00 | Sep 2023 | 4.0 MB | **essential**; the latest version in the set, and the one the emulator profile targets |

Each lives in its own folder under `artifacts/src/firmware/`, named after its id. These are what the
[update-container tool](tools-and-code.md) inspects, unpacks and repacks, and the nine versions are
what the cross-version analysis compares. Point releases before 1.10 exist in the published histories
but are outside the set the project holds.

## Sibling-product update files

The TR-8S shares its processor family — and its update-container format — with several other Roland
instruments. A few of their update files are kept as **comparison sources**: because the application
images are built for the same SoC, a peripheral block or a boot step that appears identically across
products is chip-level, while one that appears in only a single product is specific to it. That
cross-product reading is what lets the analysis tell an on-chip SoC peripheral apart from a
TR-8S-specific one (see [On-chip peripheral blocks](../analysis/internals/peripheral-blocks.md)).

| Id | Product | Version | Size | Notes |
|---|---|---|---|---|
| `tr6s_sys_v200` | TR-6S | 2.00 | 3.9 MB | the closest sibling — a smaller TR-8S-class drum machine |
| `mc101_sys_v182` | MC-101 | 1.82 | 20 MB | groovebox; the update carries extra members beyond the main application |
| `mc707_sys_v182` | MC-707 | 1.82 | 21 MB | larger groovebox; likewise a multi-member update |

These live under `artifacts/src/firmware/`, each in its own folder. They are optional comparison
material, obtained the same way as the TR-8S updates — from each product's own support
`updates_drivers` page. The project draws only structural comparisons from them; it holds and
publishes no manufacturer content from any of them.

## USB drivers

Six archives of the manufacturer's USB drivers, kept for reference. The macOS ones are `.tgz` and the
Windows ones are `.zip`; they live under `artifacts/src/drivers/`.

| Id | Platform | Size | Notes |
|---|---|---|---|
| `tr8s_macd_v100` | macOS | 2.2 MB | version 1.00 by its name [inferred] |
| `tr8s_mac11drv102` | macOS | 1.5 MB | name suggests a driver for macOS 11 [inferred] |
| `tr8s_mac14drv_m103` | macOS | 1.5 MB | name suggests a driver for macOS 14 [inferred] |
| `tr8s_m15d101` | macOS | 0.9 MB | name suggests a driver for macOS 15 [inferred] |
| `tr8s_wind_v100` | Windows | 9.4 MB | version 1.00 by its name [inferred] |
| `tr8s_w1011d_v101DL` | Windows | 5.9 MB | name suggests a driver for Windows 10 and 11 [inferred] |

Version meanings are read from the file names, not confirmed against the manufacturer's notes.

## Companion editor

| Id | What it is | Notes |
|---|---|---|
| `tr-editor-2.0.0` | the manufacturer's TR Editor, version 2.0.0, a macOS application | copied from an installed Mac (about 42 MB); the manifest identifies it by its main executable, and the rest of the bundle is unlisted |

It is the manufacturer's host-side software for the unit, kept as a reference for how that software
behaves. It sits at `artifacts/src/tr-editor/`. The version-3.00 release notes mention editor
support, which is why it is in the set.

## Kernel reference package

The firmware's kernel prints `micro T-Kernel Version 2.00.01` at start-up. The TRON Forum publishes
the matching open-source kernel, so the project keeps the published package as reference for the
analysis and as a possible base for your own firmware. It is free but needs a registration and
acceptance of the TRON Forum's licence, so you fetch it yourself from the
[TRON Forum download area](https://www.tron.org/download/). It lives under `artifacts/src/kernel/`
and is never committed.

| Id | Package | Size | Notes |
|---|---|---|---|
| `utk-2.00.00-pkg` | µT-Kernel 2.00.00 Software Package | 265 MB | the closest match: the source prints the same boot-message format with `2.00.00`; includes the Cortex-M3 port and its documents |

Kernel documents sit alongside it under `artifacts/src/docs/`:

| Id | Document | Pages | Notes |
|---|---|---|---|
| `TEF020-S004-02.00.02_en` | µT-Kernel 2.0 Specification, December 2014 (English) | 663 | the API reference for the kernel family the firmware uses; from the [TRON Forum specifications page](https://www.tron.org/specifications/) |
| `TEF020-S004-02.00.02_en-xml` | the same µT-Kernel 2.0 Specification as DocBook XML (zip) | 38 XML files | the structured edition: one section per API call, so it converts more cleanly than the PDF |
| `TEF020-S001-02.01.00_en` | T-Kernel 2.0 Specification, December 2014 (English) | 553 | the full-kernel specification the µT-Kernel subset is defined against |
| `TEF020-S009-02.00.00_en` | T-Kernel 2.0 Extension (T2EX) Specification, December 2012 (English) | 276 | the extension layer for files, memory management and more; **inferred** to be relevant because the firmware has a file system and standard I/O, but not shown |
| `TEF020-S001-02.00.00_en-man` | T-Kernel 2.0 Specification as English man pages (tar) | 280 pages | an older edition (2.00.00) of the full T-Kernel API, one page per call; the µT-Kernel specification already documents every call in it, so use it only to cross-check wording or edition |
| `TEF000-219-200401` | T-License 2.2, revision of April 2020 (Japanese) | 12 | the current licence text; the 2.00.00 package carries the older 2.0 text in English |

The full T-Kernel, the older 1.x UCT package and the RL78 port were looked at and dropped as not
relevant. **Observed:** no 2.00.01 µT-Kernel package was found, so the firmware is one patch level
above the 2.00.00 source. **Inferred:** the two are close enough to compare function shapes, with small
differences. Read the licences in the package before using it; the sources name T-License 2.0, and
the package also carries GNU components for its toolchain.

## Manuals

| Id | Document | Pages | Size |
|---|---|---|---|
| `TR-8S_eng03_W` | Owner's Manual (English) | 24 | 3.0 MB |
| `TR-8S_Reference_eng05_W` | Reference Manual (English) | 56 | 3.3 MB |

Both are public PDFs from the manufacturer's static asset host; the manifest has the exact URLs. The
owner's manual covers the basics, and the reference manual has the parameter tables and detailed
operation. They live under `artifacts/src/docs/`.

## Derived products

Products are made from a source file, never downloaded. Each names the entry it came from. Products are named for what they are (`utk-spec` is the µT-Kernel specification,
`tk-man` the T-Kernel man pages, `t2ex-spec` the T2EX specification); the manifest `info` and the
"Made from" column give the original TRON Forum file.

`make products` builds all of them for you from whichever sources you have, and lists the ones it
could not build (see [bring your own files](bring-your-own-files.md#build-the-derived-products)).

| Id | Made from | What it is | Made by |
|---|---|---|---|
| `tr8s-owners-manual-md` | `TR-8S_eng03_W` | the owner's manual as markdown, with a page marker per page | `make pdf2md ID=TR-8S_eng03_W NAME=tr8s-owners-manual` |
| `tr8s-reference-manual-md` | `TR-8S_Reference_eng05_W` | the reference manual as markdown, with a page marker per page | `make pdf2md ID=TR-8S_Reference_eng05_W NAME=tr8s-reference-manual` |
| `utk-spec-md` | `TEF020-S004-02.00.02_en-xml` | the µT-Kernel specification as markdown from the XML edition; the best copy for looking up an API call | `make docbook2md ID=TEF020-S004-02.00.02_en-xml NAME=utk-spec` |
| `t2ex-spec-md` | `TEF020-S009-02.00.00_en` | the T2EX specification as markdown, with a page marker per page | `make pdf2md ID=TEF020-S009-02.00.00_en NAME=t2ex-spec` |
| `tk-man-txt` | `TEF020-S001-02.00.00_en-man` | the T-Kernel man pages rendered as one plain-text file (279 pages, each under a `=== name ===` line); the best copy for looking up a T-Kernel call | `make man2txt ID=TEF020-S001-02.00.00_en-man NAME=tk-man` |
| `utk-2.00.00-source` | `utk-2.00.00-pkg` | the µT-Kernel 2.00.00 source tarball, extracted unchanged from the package | `unzip -p` on the package |
| `utk-2.00.00-tree` | `utk-2.00.00-pkg` | the source tarball unpacked (about 730 files); the manifest identifies it by one file, `sysmain.h`, which holds the boot message | `tar -xzf` on the tarball |
| `t-license-2.0` | `utk-2.00.00-pkg` | the official T-License 2.0 text (English PDF) shipped in the package | `unzip -p` on the package |
| `tr8s_sys_v300-app` | `tr8s_sys_v300` | the v3.00 application image the [emulator](emulator.md) runs | you produce it privately; this project describes no method |

The markdown files are searchable and citable by page, and they stay out of the repository like the
PDFs. The application image is the one product here that the repository cannot help you make.

## One entry that is not described

The manifest holds one further entry for private, user-supplied material. It is deliberately not
described here: the project hosts none of it and documents no way to obtain it. See
[Firmware image and encryption](../concepts/firmware-image-and-encryption.md) for the stance behind
that.

## Keeping this page honest

A check in `make test-public` fails if a manifest entry is missing from this page, so a new artifact
cannot be added without describing it here.
