---
title: Tools and code
summary: "A tour of the code in the repository: what each project does, how the folders are organised, how the two test tiers work, and where private analysis output belongs."
status: draft
sources:
  - src/README.md
  - tools/
parent: Guides
nav_order: 5
---

# Tools and code

The docs are the main product, but the repository also carries code that checks them and lets you
work on your own unit. This page is the map.

## Two places for code

- **`tools/`** is for the repository itself: the manifest checker, the manual converter, the
  publishing guard. Contributor tooling lives here.
- **`src/`** is for working with the TR-8S: format readers, the emulator, analysis, patching and
  our own firmware code. One self-contained project per folder, organised by domain.

```text
src/
  formats/    readers, writers and validators for TR-8S file formats
  emulator/   run the firmware, or parts of it, off the device
  analysis/   static-analysis tools that produce what the analysis docs record
  patching/   tools that apply minimal, clean patches to an image you own
  device/     our own original code that runs on the TR-8S
```

`analysis/`, `patching/` and `device/` are placeholders for now.

## What exists today

| Project | Language | What it does |
|---|---|---|
| `src/formats/tr8s-core` | Rust, no dependencies | Reads and writes the preset container, .t8p pattern exports and debug TSV dumps, with typed pattern, kit and tone views. Unknown fields are kept as raw bytes, so an unmodified file round-trips byte for byte. Includes an inspection tool. See the [format docs](../analysis/formats/index.md). |
| `src/formats/update-container` | Python | Inspects, unpacks, verifies and repacks the update file. The program member is carried through verbatim; the tool never decrypts or re-encrypts anything. |
| `src/formats/init-param` | Python | Inspects, decodes and verifies the plaintext factory preset container: checks the three redundant copies, the trailer and every section checksum. Read-only; verified against all nine versions. See the [init / parameter file](../analysis/formats/init-param.md). |
| `src/formats/sysex` | Python | A small generic codec for Roland-style SysEx: checksum, 7-bit packing, framing. The caller supplies the header, because the TR-8S model id is an [open question](../analysis/open-questions.md). |
| `src/emulator/unicorn-py` | Python | The function-level emulator. See [Running the emulator](emulator.md). |
| `tools/artifacts` | shell | Checks your files against the manifest and builds the derived products you have sources for (`make products`), reporting what is missing. See [Bring your own files](bring-your-own-files.md). |
| `tools/pdf2md` | Python | Converts the manuals to searchable markdown. |
| `tools/docbook2md` | Python, standard library only | Converts a DocBook XML specification package to markdown, one section per API call. Cleaner than converting the PDF where an XML edition exists. |
| `tools/man2txt` | Python, standard library; needs `mandoc` or `man` | Renders a tar of gzipped man pages as one plain-text file for searching. |

## Two test tiers

Every project may define two make targets.

| Target | Needs | Where it runs |
|---|---|---|
| `make test-public` | synthetic data only | locally and in GitHub CI on every push |
| `make test-byo` | your own files in `artifacts/` or `local/` | your machine only; skips with a message if the inputs are missing |

CI never has Roland files, so anything that needs firmware, manuals or drivers belongs in
`test-byo`. Run `make test-public` from the repo root to run every project's public tests.

## Writing a new project

- Put it in `src/DOMAIN/NAME/` with a README that says what it is, which inputs it takes from
  `artifacts/`, and its policy note.
- Use the language's native layout and give it the two make targets.
- Keep firmware-derived values out of the code. Per-version addresses and similar data belong in
  a data file, as the emulator's address profile does, and anything that is not safe to publish
  stays in a gitignored place.
- Avoid folder names the repo's ignore rules swallow, such as `firmware`, `build`, `images` and
  `local`, at any depth.
- Run the publishing guard before committing.

## Where private work goes

Decompiler output, disassembly, analysis databases and raw notes never go under a tracked path.
Use the gitignored `local/` folder for scratch, and a separate private repository for anything
worth keeping and versioning. Write the conclusions up in these docs in your own words.

The rules behind all of this are in the
[publishing policy](https://github.com/marekstodolny/libre-tr8s/blob/main/PUBLISHING-POLICY.md).
