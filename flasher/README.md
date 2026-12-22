# libre-tr8s flasher

A browser flasher for the Roland TR-8S: pick a firmware or a community mod, it
verifies the bytes by SHA-256, writes `TR8S_UP.BIN` to the unit's USB update
volume, and reads it back to confirm. Static site (Vite + React + TypeScript),
deployed to GitHub Pages at `…/libre-tr8s/flasher/`.

> **Bring your own firmware.** No Roland firmware lives here. Stock images come
> from Roland's own support page; the flasher only ever reads a file *you*
> supply and applies our own clean binary diffs to it in your browser.

Chromium-desktop only (uses the File System Access API).

## Develop

```bash
npm install
npm run dev        # http://localhost:5173  (regenerates manifest first)
npm run build      # -> dist/   (static; manifest generated into dist/)
npm run typecheck  # tsc --noEmit
npm run preview    # serve the production build
```

## Where things come from

- **Firmware** is listed live from the repo's GitHub Releases
  (`src/lib/data.ts`), not bundled.
- **Mods** come from a **generated manifest** — there is no hand-maintained
  catalog, and no separate source area. The source of truth is the CFW build tree
  under `../src/cfw`:
  - `src/cfw/targets/<t>/target.json` → `fingerprints.update_file` becomes a
    **base** (device, version, stock fingerprints).
  - `src/cfw/builds/<b>/build.json` with a `bps` block → a **mod** (name,
    summary, detail, result hash).
  - `src/cfw/builds/<b>/bps/patch.bps` — the clean binary diff, built by
    `src/cfw/tools/make_bps.py` and committed next to its build.
  - `src/cfw/builds/<b>/bps/NOTE.md` — what the patch changes and why it is
    publishable.

  `tools/gen-manifest.mjs` scans these, verifies each patch's own CRC and that it
  was built against its declared base, and writes `manifest.json` at build time.

## Add a mod

A mod is a BPS add-on to a CFW build (see `../src/cfw/README.md`). On your own
machine, from your own firmware:

1. Build + emulate the modified image: `python3 src/cfw/build.py <build.json> <decrypted-image>`.
2. Re-encrypt + repack it into an update file (local/crypto), then
   `python3 src/cfw/tools/make_bps.py <stock> <modded> -o src/cfw/builds/<b>/bps/patch.bps`.
3. Add a `bps` block to the build's `build.json` (id, name, summary, detail,
   `result_sha256`) and write `bps/NOTE.md`.
4. Commit. The manifest rebuilds itself; the publishing guard checks the `.bps`.

No firmware, no keys, no decrypted images — see `../PUBLISHING-POLICY.md`.

## Layout

```
src/
  main.tsx  App.tsx  types.ts  styles.css
  lib/   data.ts (releases + manifest)  hash.ts  bps.ts (applier)  unzip.ts  autoflash.ts
  components/  catalog, flows (firmware / mod / bring-your-own), chrome, Y2K window chrome
tools/  gen-manifest.mjs      build manifest.json from ../src/cfw (targets + builds)
```

The mods themselves live in the CFW build tree (`../src/cfw/targets`,
`../src/cfw/builds`), not here — the flasher only reads the generated manifest.

## Acknowledgements

The BPS patch applier (`src/lib/bps.ts`) implements the
[BPS binary-patch format](https://www.romhacking.net/documents/746/) and shares
its canonical decode with **[RomPatcher.js](https://github.com/marcrobledo/RomPatcher.js)**
by Marc Robledo (MIT). That file is attributed and licensed MIT accordingly; the
rest of the flasher follows the repo's default licensing (see `../REUSE.toml`).
