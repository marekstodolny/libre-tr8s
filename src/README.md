# src/

Code for working with the TR-8S: emulators, format tools, analysis, patching, own firmware.
Contributor tooling for the repo itself (artifacts, docs, guard) lives in `tools/`, not here.

```
src/
  emulator/   run firmware (or parts of it) off-device: Unicorn today, others later, UI/LCD/controls
  formats/    readers/writers/validators for TR-8S file formats (.t8p, presets, containers)
  analysis/   static-analysis tools and harnesses that produce what docs/analysis/ records
  patching/   tools that apply minimal, clean patches (never patched images)
  device/     our own original code that runs on the TR-8S
```

One self-contained project per folder, `src/<domain>/<project>/`, in whatever language fits. Each project has:

- a `README.md`: what it is, which `artifacts/` inputs it needs, any policy note
- a `Makefile` with the targets below (both optional; missing means "nothing to run")

## Tests: two tiers

| Target | Needs | Runs in |
|---|---|---|
| `make test-public` | synthetic data only | GitHub CI and locally |
| `make test-byo` | your own files in `artifacts/` (BYO = Bring Your Own) | your machine only |

CI never has Roland files, so anything needing firmware, manuals or drivers is `test-byo`. A
`test-byo` target must skip with a message when its inputs are missing, not fail.

## Rules

- `PUBLISHING-POLICY.md` applies to everything here; run the `publishing-guard` before committing.
- Per-firmware-version addresses, symbol maps and other firmware-derived values live in
  gitignored `artifacts/`, never in `src/`. Commit only the schema/loader.
- Avoid folder names the `.gitignore` swallows: `firmware/`, `build/`, `images/`, `local/`,
  `decrypted/`, `extracted/`, `dist/`, `target/` (at any depth).
- Share code by extracting a `lib/` only when a second project needs it.
