# src/cfw — custom-firmware patches (clean-room, bring-your-own-firmware)

Small, auditable firmware **patches** for the TR-8S and the toolchain that builds
and flashes them. Everything here is our own code and clean-room facts (addresses,
encodings); **no Roland firmware, key, decryption method, or samples** live here.

## How it works — the key-free path

The toolchain never decrypts or encrypts. You bring your own **decrypted** image
(from your own unit; the decrypt step is yours and lives outside this repo), and
every step after that needs no key:

```
your decrypted image (BYO)
  -> build + plaintext inject   place our patch body, repoint one hook, apply data patches,
                                minimal-diff gate, emulate            (tools/plaintext_inject.py)
  -> keyless pack               control-word-0 plaintext container     (tools/keyless_pack.py)
  -> flash                      (you flash; no tool here flashes)
```

A TR-8S App1 image whose `crypto_ctrl` header byte marks it *not encrypted* is
loaded verbatim, so a plaintext ("control-word-0") container flashes **without the
key**. Re-encryption is possible but unnecessary, and its tooling stays out of
this repo.

## Layout

- `runtime/` — `crt0.s`, `stock.h`, `link.ld.in` for graft patch bodies, plus
  `crt0_standalone.s` / `standalone.ld.in` for 100%-own standalone images.
  Call stock functions by address via `STOCK_CALL` in graft builds.
- `features/<name>/` — one capability: C source + a descriptor. Graft features
  declare their hook/cave/data patches; standalone features are the whole
  payload and link flat at the target load address.
- `targets/<ver>/` — a target's facts: base address, cave(s), the boot-splash
  layout, and a trimmed symbol table of only the stock addresses the features use.
- `tools/` — `build_body` (compile+link a graft blob), `plaintext_inject`
  (patch a decrypted image), `keyless_pack` (plaintext container), `apply`
  (end-to-end graft build), `build_standalone` (100%-own standalone image),
  `make_bps` (a clean binary diff for publishing a mod — see below).
- `builds/<name>/` — a target × feature composition with its version. May carry a
  `bps` block in its `build.json` and a committed `bps/patch.bps` (+ `bps/NOTE.md`)
  to publish the build as a mod in the browser flasher.
- `host/` — host clients (`tr8s_monitor.py`, `usbdiag_host.py`).
- `tests/` — self-contained: they load only our compiled body into an emulator
  or exercise host protocol mocks. No firmware image is needed or shipped.

## Standalone images

A standalone feature is our own bare-metal image: `crt0_standalone.s` + the
feature C linked at the target load address, padded to the stock App1 payload
size, and wrapped by `standalone_pack` as a template-free GNU tar with one
`App1_Main` member and a control-word-0 plaintext header/trailer. It uses our
own metadata, no update-file template and no stock preset (`INIT`) member:

```sh
python3 -I src/cfw/tools/build_standalone.py \
    src/cfw/builds/usbdiag/build.json
```

The first public standalone image is **`usbdiag`** — see
[The USB diagnostic firmware](../../docs/guides/usbdiag.md) and
[`features/usbdiag/`](features/usbdiag/README.md). It is keyless, RAM-only by
default, and exposes a USB-MIDI diagnostic protocol plus read-only dumps and a
passive panel-input listener.

## Mods — publishable BPS diffs (optional add-on)

A build can also be published as a **mod**: a clean binary diff the browser
flasher ([`../../flasher`](../../flasher)) applies to a user's own stock update
file. This is opt-in — a build declares a `bps` block in its `build.json` and
commits `bps/patch.bps`; builds without one publish nothing.

Unlike the keyless flash path above, a mod lives in the **encrypted** update-file
domain, because that is what a TR-8S owner downloads and flashes:

```
stock TR8S_UP.bin (encrypted, BYO)
  -> decrypt -> build + inject -> re-encrypt -> repack   (local; needs the key, off-repo)
  -> modded TR8S_UP.bin (encrypted)
  -> make_bps.py <stock> <modded> -o builds/<b>/bps/patch.bps
```

`make_bps.py` uses **no key** — it only diffs the two update files. The published
`.bps` stores only the changed bytes (our own code, re-encrypted) and is **keyless
to apply**: the browser copies unchanged ciphertext straight from the user's file
and never decrypts. The build's `bps.result_sha256` is the integrity gate,
re-verified in the browser. The base fingerprints the mod applies against live in
its target's `fingerprints.update_file`. `flasher/tools/gen-manifest.mjs` scans
`targets/` + `builds/` and generates the flasher's `manifest.json`; there is no
hand-maintained catalog.

See a mod's `bps/NOTE.md` for its provenance (what the diff contains and why it is
publishable under `../../PUBLISHING-POLICY.md`).

## Clean-room rule

Run `python3 .claude/skills/publishing-guard/check.py` before every commit. No
key, cipher, ciphertext, firmware bytes, decompiler output, full symbol map, or
samples. Stock addresses and instruction encodings are facts and are fine here.

Design: `docs/superpowers/specs/2026-12-20-cfw-public-migration-design.md` (local).
