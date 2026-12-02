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
make artifacts-list                       # what is present / missing
make artifacts-add ARGS="src src/NAME --id ID --essential --info 'where to get it'"
make artifacts-add ARGS="out out/ID/NAME --id ID-dec --from ID --info 'how it was made'"
```

Runs on macOS, Linux and Windows (Git Bash); needs `shasum`, `sha256sum` or `openssl`.
