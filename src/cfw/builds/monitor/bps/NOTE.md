# USB-MIDI SysEx Monitor — patch provenance

`patch.bps` is a **clean binary diff** (BPS format) that turns a stock Roland
TR-8S **v3.00** system update into a community research build (monitor **0.4.0**,
in C: PING / PEEK / POKE / CALL / DMA). It is published here under the same rule
as any `.bsdiff`/`.xdelta` in this repo (`PUBLISHING-POLICY.md` → "Clean binary
diffs"): it carries **only the change**, never a redistributable copy of Roland's
firmware.

## What the patch contains

A BPS patch records a target image as a mix of *copy-from-your-source* spans
(zero bytes stored) and *literal* spans (bytes stored). For this patch:

- **Bulk of the image** — referenced from *your* stock v3.00 file, not stored.
  You must supply that file yourself; it is never in this repo.
- **Literal bytes stored** — our own monitor code (written and compiled by us,
  then re-encrypted so it drops into the encrypted image), the version boot
  splash, plus the container numbers the format needs. The monitor lives in an
  all-zero region of the stock image (the TONE-table tail), so those blocks hold
  **only our code**, not any Roland content.
- **The one grey byte-group** — the hook redirects a single branch in the stock
  image. Because the image is encrypted in 8-byte (3DES) blocks, the block(s)
  holding our redirect and our splash edits also span a few **functionally
  dictated** stock bytes (the instruction execution resumes at, and the
  surrounding splash field). There is only one correct value for those bytes, so
  they are de-minimis and not separately protectable. They are the only
  source-origin bytes in the patch.

## What the patch does **not** contain

- **No decryption or encryption key**, and no method to derive one.
- **No decrypted ("plaintext") firmware** — the stock image stays encrypted end
  to end; the patch operates on the encrypted container.
- **No reusable block of Roland's code** — you cannot reconstruct Roland's
  firmware from this patch. Applying it requires you to already own a genuine
  stock v3.00 file.

## Integrity

The real integrity gate is the **result SHA-256**, re-checked in your browser
against your own file after the patch is applied.

- Built against: stock TR-8S v3.00, update file SHA-256 `f1948e27…89f2ba`,
  size 3 983 360 bytes.
- Produces: SHA-256 `d9d5a81c…09e1119`, same size (3 983 360 bytes).

The BPS footer also carries three CRC-32s (source, target, patch). The build
step checks the patch CRC (not corrupt) and that the source CRC matches the v3.00
container. Note that this source CRC, `a0413967`, is a **container-structure
constant**, not a content fingerprint: the App1 container ends with `CRC32(body)`
in its trailer, so the whole-file CRC-32 lands on the same residue for stock and
every valid repack. It confirms "a valid v3.00 container", nothing finer —
integrity rests on the SHA-256 above.

## How it was verified

Built → emulated (ping/peek/poke/call/dma on the patched image) → flashed to a
real unit → every command confirmed live (PING reports `MON_VER 0x0400`; the DMA
read returns real mask-ROM bytes). The published `.bps`, applied to any owner's
stock file, reproduces that exact hardware-proven image.

## Use

For your own hardware and your own research. A custom build is not Roland's and
carries no warranty; flashing is at your own risk. If a build misbehaves, re-flash
the stock v3.00 update to recover.
