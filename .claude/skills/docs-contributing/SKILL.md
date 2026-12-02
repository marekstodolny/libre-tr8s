---
name: docs-contributing
description: Use when writing or editing documentation under libre-tr8s/docs/. Covers the folder structure, the required front matter and sidebar nav keys, the clean-room publishing rule, the kramdown angle-bracket gotcha, and how to preview locally.
---

# Contributing to the docs

The docs are a Jekyll + just-the-docs site under `docs/`, published to GitHub Pages. Content is
plain Markdown; keep it clean-room and agent-readable.

## Structure

```
docs/
  index.md                      home / nav root (nav_order: 1)
  concepts/                     EXPLANATION — how the device is shaped (one topic per file)
  analysis/
    formats/                    REFERENCE — the on-disk file formats
    internals/                  EVIDENCE NOTES — how the firmware behaves
    open-questions.md           resolved contradictions + what's still open
```
Each section folder has an `index.md` (the just-the-docs parent, `has_children: true`).
Concepts = explanation; Analysis = formats (byte layouts) + internals (firmware behaviour).

## Front matter (required on every page)

```yaml
---
title: <short, crisp — this is the sidebar label>
summary: <one sentence>
status: draft            # draft | stable
sources: [<repo-relative provenance, internal>]
# sidebar placement:
parent: <section title>        # e.g. Concepts, Formats, Internals, Analysis
grand_parent: Analysis         # ONLY for formats/ and internals/ pages
nav_order: <int within the section>
---
```
- concepts page → `parent: Concepts`, `nav_order: N`
- formats page → `parent: Formats`, `grand_parent: Analysis`, `nav_order: N`
- internals page → `parent: Internals`, `grand_parent: Analysis`, `nav_order: N`
- A page with no front matter does NOT render themed — it 404s/looks raw. Always include it.

## Clean-room rule (the site is PUBLIC)

Own words only. Bare addresses (`0x60000000`) and format tables are fine as evidence. **Never**
paste firmware disassembly, decompiler output, long hex dumps, samples, or keys. See
`PUBLISHING-POLICY.md`; the `publishing-guard` pre-commit hook blocks violations.

## Writing conventions

- Tag claims **observed / inferred / unknown**; don't present inference as fact. Keep open
  questions open (link `analysis/open-questions.md`).
- **Angle-bracket gotcha:** kramdown parses `<placeholder>` as an HTML tag, which silently eats
  the rest of the page (e.g. `<data>`, `<addr>`). Put any byte/frame example with `<...>` in a
  **fenced code block** (```), never in prose or in a multi-line inline-code span.
- One topic per file; link between pages with relative `.md` links (GitHub Pages rewrites them,
  and so does the local preview). Link a section with its `index.md`, never a bare
  `../section/` directory path: that is not rewritten and 404s from a page's pretty URL.

## Preview

```sh
make docs        # live site at http://localhost:4000 (auto-reloads on save); Ctrl-C to stop
make docs-stop   # remove a stray container
make docs-image  # build the preview image (done automatically by make docs when missing)
```
Needs Docker. The first `make docs` builds a small image once from `tools/docs/Dockerfile` (gems
baked in, native on Apple Silicon); after that it starts in a couple of seconds, with `docs/`
mounted at `/site`. The image is tagged with a hash of the Dockerfile and `docs/Gemfile`, so it
rebuilds only when one changes. Uses `docs/_config_local.yml` + `docs/Gemfile` (the local,
gem-based theme); the published build uses `docs/_config.yml` (`remote_theme`). Both render
just-the-docs identically. The local config enables `jekyll-relative-links` (listed in
`docs/Gemfile`) so `.md` links are rewritten as on GitHub Pages; without it they 404 in the preview.
