#!/usr/bin/env python3
"""Count in-image literal words that name a global (or a strided run of globals).

Usage: refscan.py IMAGE BASE TARGET [STRIDE KMAX]

Without STRIDE/KMAX, reports every 4-byte word in the image equal to TARGET.
With STRIDE and KMAX, reports every word equal to TARGET + k*STRIDE for k in
0..KMAX (inclusive), one line per k that has hits.  Each hit prints the address
of the literal word, not its file offset, so the result can be cross-checked
against an xref listing.

Created to answer "is this global a singleton or the first of an array?" without
hand-reading hex: a single-object design shows hits only at k=0; an array walked
by one routine shows a contiguous run of k with hits from the same code region.

Output is deterministic (sorted by k, then address), so stdout can be hashed as
an output_digest.
"""
import struct
import sys


def main(argv):
    if len(argv) < 4:
        raise SystemExit(__doc__)
    image, base_s, target_s = argv[1:4]
    stride = int(argv[4], 0) if len(argv) > 4 else None
    kmax = int(argv[5]) if len(argv) > 5 else 0
    base = int(base_s, 0)
    target = int(target_s, 0)

    data = open(image, "rb").read()
    words = {}
    for off in range(0, len(data) - 3, 4):
        w = struct.unpack_from("<I", data, off)[0]
        words.setdefault(w, []).append(base + off)

    print("image:%s base:%#x target:%#x" % (image.rsplit("/", 1)[-1], base, target))
    if stride is not None:
        print("stride:%#x kmax:%d" % (stride, kmax))
    total = 0
    ks = range(0, kmax + 1) if stride is not None else [0]
    for k in ks:
        t = target + (k * stride if stride is not None else 0)
        hits = sorted(words.get(t, []))
        if not hits:
            continue
        total += len(hits)
        print("%s k=%d -> %d hit(s): %s" % (
            hex(t), k, len(hits), " ".join(hex(a) for a in hits)))
    print("total_hits:%d" % total)


if __name__ == "__main__":
    main(sys.argv)
