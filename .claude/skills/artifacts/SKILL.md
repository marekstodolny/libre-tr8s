---
name: artifacts
description: Use when adding, updating, listing or verifying bring-your-own files in libre-tr8s/artifacts/ (firmware images, decrypted/extracted products), or when editing artifacts/MANIFEST. Covers the src/out layout, the manifest format, essential/source rules, and the make targets.
---

# artifacts

BYO files live in `artifacts/` (gitignored). Only `artifacts/MANIFEST` (expected sha256 per file)
and `artifacts/README.md` are committed. Nothing Roland-made ever enters git
(`PUBLISHING-POLICY.md`).

## Layout

- `artifacts/src/` — files the contributor obtains themselves. Subdirectories allowed.
- `artifacts/out/` — products derived from a `src` file. Subdirectories allowed; grouping under
  the source's name (`out/<src-id>/…`) is the convention.

## Manifest

`artifacts/MANIFEST`: tab-separated, `#` comments, seven fields, **all non-empty** (`-` = none):

`kind  id  path  sha256  essential|-  from|-  info`

`path` is relative to `artifacts/`. `info` = where to obtain it (`src`) or how it was made (`out`).
`info` names a project tool or docs page — **never** keys, IVs, or other protection-circumvention
parameters (`PUBLISHING-POLICY.md`).
`from` = the `src` id an `out` was derived from. An `out` row may carry an optional eighth field,
the **recipe** (`pdf2md [name]`, `docbook2md [name]`, `man2txt [name]`, `unzip-member <path-in-zip>`,
`untar-gz <out-id> <dir>`), which `make products` runs; add it with `--recipe`. A new product
needs a recipe unless it has no public method. Don't hand-edit rows with an editor that turns
tabs into spaces; prefer `make artifacts-add`.

## Commands

```sh
make artifacts-check    # verify; exit 1 on failure
make artifacts-list     # entries + present/missing
make products           # build every product whose sources are present; prints NOT BUILT / FAILED sections
make artifacts-add ARGS="src src/NAME --id ID --essential --info 'where to get it'"
make artifacts-add ARGS="out out/ID/NAME --id ID-dec --from ID --info 'how it was made'"
```

`add` refuses: duplicate id, missing file, path outside the kind's dir, `src` without `--info`,
`out` without a valid `--from`. `--id` defaults to the file name without extension.

## Check semantics

| Entry | Missing | Hash differs |
|---|---|---|
| `src` essential | **fail**, prints `info` as the source | **fail** |
| `src` optional | note | **fail** |
| `out` | silent | warn only |
| file not in manifest | note (`unlisted`) | — |

## Workflow

1. Contributor places the file under `artifacts/src/` (or produces it under `artifacts/out/`).
2. `make artifacts-add ARGS=…` records the hash. Mark `--essential` only for files docs/tools
   cannot work without, and always give a real `--info` source.
3. `make artifacts-check`.
4. Before committing the manifest change, run the **publishing-guard** skill. The guard blocks
   anything under `artifacts/` except `MANIFEST` and `README.md`.

When a hash changes because the user has a different firmware version, add a new entry under a
**versioned path** (`src/fw140/...`, `src/fw150/...`) — the manifest also records which versions
the docs refer to. `add` refuses a second entry for the same path.
