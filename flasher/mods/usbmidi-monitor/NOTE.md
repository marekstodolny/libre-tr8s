# USB-MIDI SysEx Monitor — patch provenance

`patch.bps` is a **clean binary diff** (BPS format) that turns a stock Roland
TR-8S **v3.00** system update into a community research build. It is published
here under the same rule as any `.bsdiff`/`.xdelta` in this repo
(`PUBLISHING-POLICY.md` → "Clean binary diffs"): it carries **only the change**,
never a redistributable copy of Roland's firmware.

## What the patch contains

A BPS patch records a target image as a mix of *copy-from-your-source* spans
(zero bytes stored) and *literal* spans (bytes stored). For this patch:

- **Bulk of the image** — referenced from *your* stock v3.00 file, not stored.
  You must supply that file yourself; it is never in this repo.
- **Literal bytes stored** — our own monitor code (assembled by us, then
  re-encrypted so it drops into the encrypted image), plus the container numbers
  the format needs.
- **The one grey byte-group** — the hook redirects one branch in the stock image.
  Because the image is encrypted in 8-byte (3DES) blocks, the single block that
  holds our new branch also holds the **4-byte resume instruction** that
  execution falls back to. Those 4 bytes are functionally dictated (there is only
  one correct instruction to resume at that address), so they are de-minimis and
  not separately protectable. They are the only source-origin bytes in the patch.

## What the patch does **not** contain

- **No decryption or encryption key**, and no method to derive one.
- **No decrypted ("plaintext") firmware** — the stock image stays encrypted end
  to end; the patch operates on the encrypted container.
- **No reusable block of Roland's code** — you cannot reconstruct Roland's
  firmware from this patch. Applying it requires you to already own a genuine
  stock v3.00 file.

## Integrity

The BPS footer carries three CRC-32s: of the source it was built against, of the
resulting image, and of the patch itself. The build step verifies the patch CRC
and that the source CRC matches the stock v3.00 fingerprint. The flasher, in your
browser, re-checks the result against your own file after applying.

- Built against: stock TR-8S v3.00, source CRC-32 `a0413967`,
  SHA-256 `f1948e27…89f2ba`.
- Produces: SHA-256 `42c4242e…6e3edb`, same size (3 983 360 bytes).

## Use

For your own hardware and your own research. A custom build is not Roland's and
carries no warranty; flashing is at your own risk. If a build misbehaves,
re-flash the stock v3.00 update to recover.
