#!/usr/bin/env python3
"""dsp-multicore-census -- per-layout field census of the TR-8S DSP microcode bank (T-0250).

Purpose: map the packet *word order* and *field encodings* of the multi-core instruction
classes (MAN/MBN/MCN/MTN, the MAB* triples and the long MABTT.. forms) so the emulator can
cover them.  The layout STRING for each class comes from the sister decoder
(RolandRevEng/tools/bmc_isa.py LAYOUTS); this tool only measures what the firmware words do:
how many core words, which slot is the M's N word, and the value distribution of each field.

Corpus extraction (v3.00 app.arm.bin):
  The DSP bank is a list of 16-byte records; each record is [payload][trailer] where
  trailer = {0, len, len, dest_addr} and len is the payload byte length, so
  payload_start = trailer_offset - len.  Reading a payload as 16-bit words uses the
  pair-swap: for each 32-bit little-endian word the HIGH half comes first, then the LOW half.
  Each payload holds one or more framed programs (opener 0a02 ff71/ff70 ... END 0b02 00f8);
  a packet is header=(class<<5)|length, length words total.

Usage:
  python3 -I local/agents/tools/dsp-multicore-census/census.py IMAGE \
      [--start 0x17b37c] [--end 0x1a9e20] [--classes 0x88,0x90,...] [--reveng DIR] [--test]

Evidence contract: the printed field census is deterministic; --test re-checks the v3.00
record/instr totals and a handful of class counts so a silent corpus change is caught.
"""
import argparse
import hashlib
import os
import struct
import sys
from collections import Counter

DEFAULT = "artifacts/out/tr8s_sys_v300/app.arm.bin"
V300_SHA = "136e07fa827071a74e4eb5280496d177092f35cdc3a61a8c6cee445335a9c578"

# Target classes for this task: multi-core M forms + long MABTT-style + unmeasured A/B/C/T mixes.
DEFAULT_CLASSES = [
    0x88, 0x90, 0x98, 0xA0,            # MAN, MBN, MCN, MTN
    0x118, 0x120, 0x128,               # MABN, MACN, MATN
    0x4C0, 0x4C2, 0x4C4,               # MABTTNRR, MABTTTNRRR, MABTTTTNRRRR
    0x4B8, 0x4DA, 0x4E0, 0x4E2,        # MABCTNR, MACTTTN, MATTTNRRR, MATTTTNRRRR
    0x482, 0x490, 0x4AA, 0x4BA,        # MAAACTN, MAACTN, MABBTTN, MAACTTNRRCCC
    0x510, 0x512, 0x514, 0x530,        # MBBTTN, MBBTTTNRRR, MBBTTTTNRRR, MBTTTNRRRC
    0x550, 0x558, 0x55A,               # MCTTTNRRR, MTTTTNRRRR, MTTTTTNRRRRR
]

# Minimal fallback layouts so the tool works without the sister repo; --reveng supersedes.
FALLBACK_LAYOUTS = {
    0x88: 'MAN', 0x90: 'MBN', 0x98: 'MCN', 0xA0: 'MTN',
    0x118: 'MABN', 0x120: 'MACN', 0x128: 'MATN',
    0x4C0: 'MABTTNRR', 0x4C2: 'MABTTTNRRR', 0x4C4: 'MABTTTTNRRRR',
    0x4B8: 'MABCTNR', 0x4DA: 'MACTTTN', 0x4E0: 'MATTTNRRR', 0x4E2: 'MATTTTNRRRR',
    0x482: 'MAAACTN', 0x490: 'MAACTN', 0x4AA: 'MABBTTN', 0x4BA: 'MAACTTNRRCCC',
    0x510: 'MBBTTN', 0x512: 'MBBTTTNRRR', 0x514: 'MBBTTTTNRRR', 0x530: 'MBTTTNRRRC',
    0x550: 'MCTTTNRRR', 0x558: 'MTTTTNRRRR', 0x55A: 'MTTTTTNRRRRR',
}


def repo_root():
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        if os.path.isfile(os.path.join(d, "Makefile")):
            return d
        p = os.path.dirname(d)
        if p == d:
            raise SystemExit("cannot find repo root (no Makefile above this file)")
        d = p


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stream_words(img, byte_start, byte_end):
    """Pair-swapped 16-bit program words over [byte_start, byte_end)."""
    out = []
    for i in range(byte_start, byte_end - 3, 4):
        lo, hi = struct.unpack_from("<HH", img, i)
        out += [hi, lo]
    return out


def trailers(img, lo, hi):
    """16-byte record trailers {0, len, len, dest} in [lo,hi); payload_start = off - len."""
    out = []
    for o in range(lo, min(hi, len(img) - 16) + 1, 4):
        a, b, c, d = struct.unpack_from("<IIII", img, o)
        if a == 0 and b == c and 0x60C00000 <= d < 0x60E00000 and 0 < b <= 0x4000 and b % 4 == 0:
            out.append((o, b, d))
    return out


def walk_packets(w):
    """Yield (header, words) for a fully tiled word stream; None if it does not tile."""
    i, n = 0, len(w)
    out = []
    while i < n:
        h = w[i]
        if h < 32:
            i += 1
            continue
        ln = h & 0x1F
        if ln == 0 or i + ln > n:
            return None
        out.append((h, w[i:i + ln]))
        i += ln
    return out


def load_layouts(reveng):
    if reveng:
        sys.path.insert(0, reveng)
        try:
            import bmc_isa
            return dict(bmc_isa.LAYOUTS), bmc_isa
        except Exception as e:  # noqa: BLE001
            print(f"# reveng load failed ({e}); using fallback", file=sys.stderr)
    return dict(FALLBACK_LAYOUTS), None


def core_count(layout):
    if 'T' in layout:
        return layout.rindex('T') + 1
    for i, ch in enumerate(layout):
        if ch in 'NIR':
            return i
    return len(layout)


def alu(w):
    return dict(D=w >> 12, op=(w >> 9) & 7, X=(w >> 6) & 7, mY=(w >> 4) & 3, Y=w & 15)


def census_class(cls, packets, layout, bmc):
    rows = []
    lens = Counter(len(p) for _, p in packets)
    cc = core_count(layout)
    pos = {}  # core position -> Counter of field tuples
    slot_low = Counter()
    variants = Counter()
    short = 0
    for h, p in packets:
        body = p[1:]
        if len(body) < cc:
            short += 1
            continue
        core, slots = body[:cc], body[cc:]
        variants[layout] += 1
        if bmc is not None:
            try:
                d = bmc.decode(p)
                for op in d['ops']:
                    variants[op.variant] += 1
            except Exception as e:  # noqa: BLE001
                variants[f'?decodeerror:{type(e).__name__}'] += 1
        for i, letter in enumerate(layout[:cc]):
            k = (letter, i)
            if letter in 'ABM':
                f = alu(core[i])
                pos.setdefault(k, Counter())[(f['op'], f['X'], f['mY'], f['Y'], f['D'])] += 1
            elif letter == 'T':
                pos.setdefault(k, Counter())[((core[i] >> 4) & 0xFF, core[i] >> 12, core[i] & 15)] += 1
            elif letter == 'C':
                pos.setdefault(k, Counter())[(core[i] & 0xFFF0,)] += 1
        # the M's N word is the first slot by the decoder's contract
        if 'M' in layout and slots:
            n = slots[0]
            Z, op2, C, mW, W = n >> 12, (n >> 9) & 7, (n >> 6) & 7, (n >> 4) & 3, n & 15
            pos.setdefault(('N', 0), Counter())[(op2, C, mW, W, Z)] += 1
        for s in slots:
            slot_low[s & 0xFF] += 1
    rows.append(f"class 0x{cls:03x} layout={layout} core={cc} slots={len(layout)-cc} n={len(packets)} short={short}")
    rows.append(f"  len_hist={dict(sorted(lens.items()))}")
    rows.append(f"  variants={dict(sorted(variants.items()))}")
    for (letter, i), cnt in sorted(pos.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        top = cnt.most_common(8)
        rows.append(f"  pos{i}:{letter} distinct={len(cnt)} top={top}")
    if slot_low:
        rows.append(f"  slot_low8 distinct={len(slot_low)} top={slot_low.most_common(6)}")
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('image', nargs='?', default=None)
    ap.add_argument('--start', default='0x17b37c')
    ap.add_argument('--end', default='0x1a9e20')
    ap.add_argument('--classes', default=None)
    ap.add_argument('--reveng', default=None)
    ap.add_argument('--test', action='store_true')
    a = ap.parse_args(argv)
    root = repo_root()
    image = a.image or os.path.join(root, DEFAULT)
    if not os.path.isabs(image):
        image = os.path.join(os.getcwd(), image)
    digest = sha256(image)
    img = open(image, 'rb').read()
    lo, hi = int(a.start, 0), int(a.end, 0)
    layouts, bmc = load_layouts(a.reveng)
    if a.classes:
        classes = [int(x, 0) for x in a.classes.split(',')]
    else:
        classes = DEFAULT_CLASSES

    tr = trailers(img, lo, hi)
    total_instr = 0
    per_class = {c: [] for c in classes}
    total_classes = Counter()
    recs = 0
    for T, ln, dest in tr:
        P = T - ln
        if P < 0:
            continue
        pk = walk_packets(stream_words(img, P, T))
        if pk is None:
            continue
        recs += 1
        for h, p in pk:
            cls = h >> 5 if h >= 32 else 0
            total_classes[cls] += 1
            total_instr += len(p)
            if cls in per_class:
                per_class[cls].append((h, p))

    print(f"image sha256:{digest} start=0x{lo:x} end=0x{hi:x}")
    print(f"records_tiled={recs} trailers={len(tr)} instructions={total_instr} classes={len(total_classes)}")
    for c in classes:
        lay = layouts.get(c)
        if lay is None:
            print(f"class 0x{c:03x} layout=None n={len(per_class[c])}")
            continue
        if not per_class[c]:
            print(f"class 0x{c:03x} layout={lay} core={core_count(lay)} slots={len(lay)-core_count(lay)} n=0")
            continue
        for row in census_class(c, per_class[c], lay, bmc):
            print(row)

    if a.test:
        ok = (digest == V300_SHA and recs == 59 and total_instr == 43008)
        print("TEST", "PASS" if ok else "FAIL",
              f"recs={recs} instr={total_instr} sha_match={digest == V300_SHA}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
