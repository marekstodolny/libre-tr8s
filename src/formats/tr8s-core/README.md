# tr8s-core

Rust (std only, no dependencies) readers/writers/validators for TR-8S data files: the `.tr8s`
preset container, `T8P ` pattern exports, and debug-menu TSV dumps, with typed `Pattern`/`Kit`/
`Tone` views. Unknown fields are kept as raw bytes, so an unmodified file round-trips
byte-for-byte; CRCs are recomputed on write. Formats are documented in `docs/analysis/formats/`.

Includes the `tr8s-inspect` CLI (`cargo run --bin tr8s-inspect -- <file>`).

```sh
make test-public   # unit tests, synthetic data only (runs in CI)
make test-byo      # fixture tests; reads your own files under <repo>/local/, skips if absent
```

**Policy:** no firmware-derived tables, factory presets or real device dumps in this directory.
The fixtures live in gitignored `local/` and are never committed.
