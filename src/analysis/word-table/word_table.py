#!/usr/bin/env python3
"""Dump a fixed-width table of little-endian u32 words from a raw image.

Usage: word_table.py IMAGE BASE_HEX START_HEX COUNT [STRIDE]

Addresses must carry a 0x prefix; COUNT and STRIDE are plain decimal.

Prints one line per slot: index, address, raw word, and a classification
(code=word lies inside the image, zero=0, data=otherwise). Created to count
pointer/zero pairs in a static table without hand-reading hex. Output is
deterministic, so stdout can be hashed as an output_digest.
"""
import struct
import sys


def main(argv):
    if len(argv) < 5:
        raise SystemExit(__doc__)
    image, base_s, start_s, count_s = argv[1:5]
    stride = int(argv[5]) if len(argv) > 5 else 4
    base = int(base_s, 0)
    start = int(start_s, 0)
    count = int(count_s)
    data = open(image, "rb").read()
    end = base + len(data)
    for i in range(count):
        a = start + i * stride
        off = a - base
        if off < 0 or off + 4 > len(data):
            print("%3d 0x%08x OUT-OF-IMAGE" % (i, a))
            continue
        v = struct.unpack_from("<I", data, off)[0]
        if v == 0:
            kind = "zero"
        elif base <= v < end:
            kind = "code"
        else:
            kind = "data"
        print("%3d 0x%08x 0x%08x %s" % (i, a, v, kind))


if __name__ == "__main__":
    main(sys.argv)
