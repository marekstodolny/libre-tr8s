# artifacts/

Bring-your-own files live here. **Everything in this directory is gitignored except this README
and `MANIFEST`** — never commit firmware, samples, or anything derived from them
(see `PUBLISHING-POLICY.md`).

- `src/` — files you obtain yourself (e.g. a firmware update image). Subdirectories are fine.
- `out/` — products derived from `src/` files (decrypted/extracted output). Subdirectories are fine.
- `MANIFEST` — committed list of expected files with sha256 checksums.

## Rules

| Entry | Missing | Hash differs |
|---|---|---|
| `src`, `essential` | **fail**, prints where to get it | **fail** |
| `src`, optional | note | **fail** |
| `out` | silent | warn only (tool versions may differ) |

Files present in `src/` or `out/` but not in `MANIFEST` are reported as `unlisted` (a note).

Keep `info` to a source URL / project tool name. Never put keys or circumvention parameters in it.
Different versions of a file go under versioned paths (`src/fw140/…`).

## Commands

```sh
make artifacts-check                      # verify; non-zero exit on failure
make products                             # build derived products from the sources you have; reports what is missing
make artifacts-list                       # what is present / missing
make artifacts-add ARGS="src src/NAME --id ID --essential --info 'where to get it'"
make artifacts-add ARGS="out out/ID/NAME --id ID-dec --from ID --info 'how it was made'"
```

## Manuals as markdown

```sh
make pdf2md ID=TR-8S_Reference_eng05_W NAME=tr8s-reference-manual   # -> out/<NAME>/<NAME>.md, id <NAME>-md
make pdf2md ID=<src-id>                  # without NAME: out/<ID>/<file>.md, id <ID>-md
```

Add `NAME=<readable-name>` to any of the converters (`pdf2md`, `docbook2md`, `man2txt`) to name the
product folder, file and id after what it is (e.g. `NAME=utk-spec` gives `out/utk-spec/utk-spec.md`,
id `utk-spec-md`); the manifest `info` keeps the original file and its `src` id.

Converts a PDF `src` entry with `pymupdf4llm` (venv auto-created in `tools/pdf2md/.venv`), one
`<!-- page N -->` marker per page so docs can cite pages. Output stays gitignored (Roland's text);
cite it from `docs/`, never copy it in. Two-column pages are converted column by column. The
script prints `check: page N ...` for pages where words from the PDF text layer are missing or
garbled in the markdown — verify those against the PDF. Tall tables with wrapped cells can still
come out as fragmented rows.

Runs on macOS, Linux and Windows (Git Bash); needs `shasum`, `sha256sum` or `openssl`.
