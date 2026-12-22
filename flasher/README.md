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
  catalog. The source of truth is on disk:
  - `bases/<id>.json` — one per stock firmware generation (device, version,
    fingerprints). Reference data.
  - `mods/<id>/mod.json` — one per mod (name, summary, base, result hash,
    provenance).
  - `mods/<id>/patch.bps` — the clean binary diff, co-located with its metadata.
  - `mods/<id>/NOTE.md` — what the patch changes and why it is publishable.

  `tools/gen-manifest.mjs` scans these, verifies each patch's own CRC and that it
  was built against its declared base, and writes `manifest.json` at build time.

## Add a mod

1. Build your modified image on your own machine, from your own firmware.
2. `python3 tools/make_patch.py <stock> <modified> mods/<id>/patch.bps`
3. Write `mods/<id>/mod.json` (copy an existing one) and a `mods/<id>/NOTE.md`.
4. Commit the folder. The manifest rebuilds itself; the publishing guard checks
   the `.bps`.

No firmware, no keys, no decrypted images — see `../PUBLISHING-POLICY.md`.

## Layout

```
src/
  main.tsx  App.tsx  types.ts  styles.css
  lib/   data.ts (releases + manifest)  hash.ts  bps.ts (applier)  unzip.ts  autoflash.ts
  components/  catalog, flows (firmware / mod / bring-your-own), chrome, Y2K window chrome
bases/<id>.json              stock firmware reference data
mods/<id>/                   patch.bps + mod.json + NOTE.md
tools/  gen-manifest.mjs      build the manifest from bases/ + mods/
        make_patch.py         author a .bps from source -> target
```
