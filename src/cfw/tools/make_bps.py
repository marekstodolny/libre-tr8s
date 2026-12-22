#!/usr/bin/env python3
"""make_bps.py -- build a BPS clean binary diff from a stock update file to a
modded one, for publishing a mod the browser flasher can apply.

    make_bps.py <stock_update_file> <modded_update_file> -o <out.bps>

Both inputs are the ENCRYPTED update file (TR8S_UP.bin): `stock` is the one the
owner downloads from Roland, `modded` is the one this project builds for them
(decrypt -> build.py inject -> re-encrypt -> repack; the decrypt/encrypt step
needs the key and stays off this machine's committed tree). This tool itself
uses NO key: it only diffs two files.

The diff is byte-for-byte over same-size images, using only SourceRead
(copy-from-the-user's-file, zero bytes stored) and TargetRead (literal) actions.
Runs that are unchanged cost zero patch bytes, so the patch carries only what
changed: our own cave code and the version splash, re-encrypted. Because the
diff is over ciphertext, a changed byte can share an 8-byte cipher block with a
few functionally-dictated stock bytes -- the only source-origin bytes a patch
can contain (de-minimis). It embeds no decryption key and no reusable block of
Roland's firmware; see the mod's bps/NOTE.md.

The published .bps is keyless to apply: the browser copies unchanged ciphertext
straight from the user's own stock file and never decrypts anything. Integrity
rests on the mod's result_sha256 (re-verified in the browser), not on the BPS
footer CRCs -- those CRCs land on a container-structure constant (see the
target's fingerprints.update_file.crc32_note).

Self-verifies by applying the patch back to <stock> and comparing to <modded>.
"""
import argparse
import hashlib
import sys
import zlib


def bps_number(n: int) -> bytes:
    """BPS variable-length number encoding."""
    out = bytearray()
    while True:
        x = n & 0x7F
        n >>= 7
        if n == 0:
            out.append(0x80 | x)
            break
        out.append(x)
        n -= 1
    return bytes(out)


def read_number(buf, pos):
    data, shift = 0, 1
    while True:
        x = buf[pos]
        pos += 1
        data += (x & 0x7F) * shift
        if x & 0x80:
            break
        shift <<= 7
        data += shift
    return data, pos


def encode(src: bytes, tgt: bytes, metadata: bytes = b"") -> bytes:
    if len(src) != len(tgt):
        raise ValueError(
            f"source ({len(src)} B) and target ({len(tgt)} B) must be the same "
            "size: an in-place firmware patch does not change the image length")
    n = len(tgt)
    p = bytearray()
    p += b"BPS1"
    p += bps_number(len(src))
    p += bps_number(len(tgt))
    p += bps_number(len(metadata))
    p += metadata

    SOURCE_READ, TARGET_READ = 0, 1
    i = 0
    while i < n:
        j = i
        if src[i] == tgt[i]:
            while j < n and src[j] == tgt[j]:
                j += 1
            length = j - i
            p += bps_number(((length - 1) << 2) | SOURCE_READ)
        else:
            while j < n and src[j] != tgt[j]:
                j += 1
            length = j - i
            p += bps_number(((length - 1) << 2) | TARGET_READ)
            p += tgt[i:j]
        i = j

    p += zlib.crc32(src).to_bytes(4, "little")
    p += zlib.crc32(tgt).to_bytes(4, "little")
    p += zlib.crc32(bytes(p)).to_bytes(4, "little")
    return bytes(p)


def apply_patch(src: bytes, patch: bytes) -> bytes:
    if patch[:4] != b"BPS1":
        raise ValueError("not a BPS1 patch")
    pos = 4
    src_size, pos = read_number(patch, pos)
    tgt_size, pos = read_number(patch, pos)
    meta_size, pos = read_number(patch, pos)
    pos += meta_size
    if len(src) != src_size:
        raise ValueError(f"source size {len(src)} != {src_size}")
    out = bytearray()
    end = len(patch) - 12
    src_rel = tgt_rel = 0
    while pos < end:
        val, pos = read_number(patch, pos)
        cmd = val & 3
        length = (val >> 2) + 1
        if cmd == 0:        # SourceRead
            o = len(out)
            out += src[o:o + length]
        elif cmd == 1:      # TargetRead
            out += patch[pos:pos + length]
            pos += length
        elif cmd == 2:      # SourceCopy
            d, pos = read_number(patch, pos)
            src_rel += (-(d >> 1)) if (d & 1) else (d >> 1)
            out += src[src_rel:src_rel + length]
            src_rel += length
        else:               # TargetCopy
            d, pos = read_number(patch, pos)
            tgt_rel += (-(d >> 1)) if (d & 1) else (d >> 1)
            for _ in range(length):
                out.append(out[tgt_rel])
                tgt_rel += 1
    if len(out) != tgt_size:
        raise ValueError(f"rebuilt size {len(out)} != {tgt_size}")
    return bytes(out)


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def make_bps(stock_path, modded_path, out_path):
    src = open(stock_path, "rb").read()
    tgt = open(modded_path, "rb").read()
    patch = encode(src, tgt)
    rebuilt = apply_patch(src, patch)
    if rebuilt != tgt:
        raise SystemExit("make_bps: self-verify FAILED (patch does not rebuild target)")
    open(out_path, "wb").write(patch)
    return {"patch": out_path, "patch_size": len(patch),
            "src_sha256": _sha(src), "tgt_sha256": _sha(tgt),
            "src_size": len(src), "tgt_size": len(tgt)}


def main(argv):
    ap = argparse.ArgumentParser(description="build a BPS clean binary diff (stock -> modded)")
    ap.add_argument("stock", help="stock update file (TR8S_UP.bin, encrypted)")
    ap.add_argument("modded", help="modded update file (TR8S_UP.bin, encrypted)")
    ap.add_argument("-o", "--out", required=True, help="output .bps path")
    a = ap.parse_args(argv)
    r = make_bps(a.stock, a.modded, a.out)
    print(f"stock   {r['src_size']:>9} B  sha {r['src_sha256']}")
    print(f"modded  {r['tgt_size']:>9} B  sha {r['tgt_sha256']}")
    print(f"patch   {r['patch_size']:>9} B  -> {r['patch']}")
    print(f"result_sha256 = {r['tgt_sha256']}   (put this in the build's bps block)")
    print("self-verify: MATCH")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
