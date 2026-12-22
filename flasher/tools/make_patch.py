#!/usr/bin/env python3
# Build a minimal, valid BPS patch (a clean binary diff) from a source (stock)
# -> target (modified) image, using only SourceRead (copy-from-the-user's-file,
# no bytes stored) and TargetRead (literal) actions. Same-size images, so
# unchanged bytes cost zero patch bytes: the patch carries only what changed.
#
# This is the authoring side of a mod. The modified image you pass as <target>
# is produced on your own machine, from your own unit's firmware; neither that
# image nor the stock source is ever committed here. Only the resulting .bps —
# the diff — is published, under PUBLISHING-POLICY.md's "clean binary diffs"
# rule. The only source-origin bytes a patch can contain are the few that share
# one encryption block with a byte we changed; everything else is our own code
# or the container numbers the format needs.
#
# Usage:  python3 make_patch.py <source> <target> <out.bps>
# It self-verifies by applying the patch back to <source> and comparing.
import sys, zlib, hashlib, argparse

def bps_number(n: int) -> bytes:
    # BPS variable-length number encoding
    out = bytearray()
    while True:
        x = n & 0x7f
        n >>= 7
        if n == 0:
            out.append(0x80 | x)
            break
        out.append(x)
        n -= 1
    return bytes(out)

def encode(src: bytes, tgt: bytes, metadata: bytes = b"") -> bytes:
    assert len(src) == len(tgt), "spike encoder assumes equal-size images"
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

def read_number(buf, pos):
    data, shift = 0, 1
    while True:
        x = buf[pos]; pos += 1
        data += (x & 0x7f) * shift
        if x & 0x80:
            break
        shift <<= 7
        data += shift
    return data, pos

def apply_patch(src: bytes, patch: bytes) -> bytes:
    assert patch[:4] == b"BPS1"
    pos = 4
    src_size, pos = read_number(patch, pos)
    tgt_size, pos = read_number(patch, pos)
    meta_size, pos = read_number(patch, pos)
    pos += meta_size
    assert len(src) == src_size, f"source size {len(src)} != {src_size}"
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
            out += patch[pos:pos + length]; pos += length
        elif cmd == 2:      # SourceCopy
            d, pos = read_number(patch, pos)
            src_rel += (-(d >> 1)) if (d & 1) else (d >> 1)
            out += src[src_rel:src_rel + length]; src_rel += length
        else:               # TargetCopy
            d, pos = read_number(patch, pos)
            tgt_rel += (-(d >> 1)) if (d & 1) else (d >> 1)
            for _ in range(length):
                out.append(out[tgt_rel]); tgt_rel += 1
    assert len(out) == tgt_size
    return bytes(out)

def sha(b): return hashlib.sha256(b).hexdigest()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source"); ap.add_argument("target"); ap.add_argument("out")
    a = ap.parse_args()
    src = open(a.source, "rb").read()
    tgt = open(a.target, "rb").read()
    patch = encode(src, tgt)
    open(a.out, "wb").write(patch)
    # self-verify: apply our own patch to the source, compare to target
    rebuilt = apply_patch(src, patch)
    ok = rebuilt == tgt
    print(f"source   {len(src):>9} B  sha {sha(src)}")
    print(f"target   {len(tgt):>9} B  sha {sha(tgt)}")
    print(f"patch    {len(patch):>9} B  -> {a.out}")
    print(f"rebuild  {'MATCH' if ok else 'MISMATCH'}  sha {sha(rebuilt)}")
    sys.exit(0 if ok else 1)
