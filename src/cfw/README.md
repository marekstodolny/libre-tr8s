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

- `runtime/` — `crt0.s`, `stock.h`, `link.ld.in`: the shim + macros a patch body
  is compiled against. Call stock functions by address via `STOCK_CALL`.
- `features/<name>/` — one capability: C source + a descriptor (hook, cave, data
  patches) + a README.
- `targets/<ver>/` — a target's facts: base address, cave(s), the boot-splash
  layout, and a trimmed symbol table of only the stock addresses the features use.
- `tools/` — `build_body` (compile+link to a flat blob), `plaintext_inject`
  (patch a decrypted image), `keyless_pack` (plaintext container), `apply`
  (end-to-end).
- `builds/<name>/` — a target × feature composition with its version.
- `tests/` — self-contained: they load only our compiled body into an emulator
  and assert golden replies. No firmware image is needed or shipped.

## Clean-room rule

Run `python3 .claude/skills/publishing-guard/check.py` before every commit. No
key, cipher, ciphertext, firmware bytes, decompiler output, full symbol map, or
samples. Stock addresses and instruction encodings are facts and are fine here.

Design: `docs/superpowers/specs/2026-12-20-cfw-public-migration-design.md` (local).
