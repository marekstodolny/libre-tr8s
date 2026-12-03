---
title: Bring your own files
summary: How to set up the firmware, manuals and other inputs this project works on, why none of them ship in the repo, and how the artifacts folder and its manifest keep them honest.
status: draft
sources:
  - artifacts/README.md
  - the publishing policy
parent: Guides
nav_order: 2
---

# Bring your own files

This repository holds **no Roland files**: no firmware, no update images, no manuals, no drivers,
no samples. Every tool and every claim in these docs works on files **you** obtain yourself. This
guide shows where they go and how the project keeps track of them.

## The artifacts folder

Everything you bring lives in `artifacts/` at the repo root. Git ignores all of it, except a
README and a manifest, so nothing placed there can be committed by accident.

```text
artifacts/
  src/        files you obtain yourself (update images, manuals, drivers, the editor app)
  out/        products derived from src files (extracted or converted output)
  MANIFEST    the committed list of expected files, with checksums
```

- **`src`** entries are the originals. Put different versions under versioned paths, for example
  one folder per firmware version.
- **`out`** entries are things you or a tool produced *from* a `src` entry. Each one names the
  entry it came from. The emulator's application image is an example: a registered product
  derived from the update file of the same version.

## The manifest

`MANIFEST` is a tab-separated list. Each row says what a file is, where it is expected, its
SHA-256, whether it is essential, what it was made from, and where you can obtain it (a URL or a
tool name). It is the one thing about your files that *is* committed, so other people can check
they hold the same bytes you do.

| Kind | If missing | If the checksum differs |
|---|---|---|
| `src`, essential | **fail** with where to get it | **fail** |
| `src`, optional | note | **fail** |
| `out` | silent (you may not have built it) | warning only, because tool versions can legitimately change output |

Files that are present but not listed are reported as a short note, rolled up to the top-level
folder rather than one line per file.

## Commands

```sh
make artifacts-check    # verify; prints a summary of essential and optional files
make artifacts-list     # what is present and what is missing
make artifacts-add ARGS="src src/NAME --id ID --essential --info 'where to get it'"
make artifacts-add ARGS="out out/ID/NAME --id ID-product --from ID --info 'how it was made'"
```

`artifacts-check` ends with lines like `essential: all 1 present` and
`optional: all 18 present`, so a glance tells you whether your set is complete. Keep the `info`
text to a source URL or a tool name. Never put keys or circumvention details in it.

## Manuals as markdown

The two official PDF manuals are listed as optional `src` entries. A converter turns a manual
into markdown so people and language models can search and cite it:

```sh
make pdf2md ID=TR-8S_Reference_eng05_W
```

It writes one markdown file per manual under `artifacts/out/`, with a page marker before each
page so references can cite page numbers, and registers the result in the manifest.

Where a publisher also ships a DocBook XML edition of a document, `make docbook2md ID=<id>` converts
that instead. It keeps the document's own structure (one section per API call, real tables,
no page-layout artefacts), so it is the better source for looking things up; the PDF version is
still the one to cite by page.

For a tar of Unix man pages, `make man2txt ID=<id>` renders every page with `mandoc` (or `man`) into
one plain-text file, each page under a `=== name ===` line. It needs `python3` and one of those
formatters.

**Limits** [observed]: two-column pages are converted column by column, and the converter prints a
warning for any page where words from the PDF text layer are missing or garbled. Tall tables with
wrapped cells can still come out as fragmented rows. Check the PDF page whenever a specific value
matters.

The converted text is the manufacturer's, so it stays out of the repo like the PDFs. Cite it from
the docs by page; never copy it in.

## What never goes in the repo

Firmware or update images (original or modified), decompiler or disassembler output, samples,
and keys. Details are in the
[publishing policy](https://github.com/marekstodolny/libre-tr8s/blob/main/PUBLISHING-POLICY.md).
Private working notes and raw analysis output belong in a gitignored `local/` folder or in a
separate private repository, never under a tracked path. Conclusions go in these docs, in your
own words.

## Related

- [Firmware image and encryption](../concepts/firmware-image-and-encryption.md): why the repo
  takes this stance.
- [Artifact catalog](artifact-catalog.md): what each file in the manifest is and where to get it.
- [Running the emulator](emulator.md) and [Tools and code](tools-and-code.md): what consumes
  these files.
