#!/usr/bin/env python3
"""store_sink.py -- find stores that land on a global, including base+offset forms.

    store_sink.py IMAGE BASE ADDR [ADDR_HI]     # report every store writing [ADDR..ADDR_HI]
    store_sink.py --selftest IMAGE BASE          # check against known TR-8S v3.00 output
    store_sink.py --self-test                    # firmware-free synthetic check (no image/key)

Why: counting literal words that equal an address answers "how many *pools* name it",
not "how many code sites use it".  Two functions can load the same pool word, and a
writer can reach the target as base+8 from a neighbouring global.  This tool tracks
`ldr rX, [pc, #n]` (literal value) and one `add rX, rY, #imm` per register, then reports
every `str/strd/strh/strb` whose base register resolves into the requested range.

Thumb image is linear-swept with the committed thumb-disasm tool (thumbv7 pinned), so
the output is a superset of executable code (data decoded as code).  That bias is safe
for absence arguments in one direction only: a hit can be spurious, but skipping is
bounded by the sweep, not by the scanner.
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def repo_root():
    d = HERE
    while d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, "Makefile")):
            return d
        d = os.path.dirname(d)
    raise SystemExit("store_sink: no repo root (Makefile) above %s" % HERE)


sys.path.insert(0, os.path.join(repo_root(), "src", "analysis", "thumb-disasm"))
import thumb_disasm  # noqa: E402

LINE = re.compile(r"^\s*([0-9a-f]{1,8}):\s+(\S+)\s*(.*)$")  # {1,8}: objdump drops leading zeros for low bases (e.g. TCM 0x01xxxxxx -> 7 digits)
STORE = re.compile(
    r"^(str|strd|strh|strb)(\.w)?\s+(\w+)(?:,\s*(\w+))?,\s*\[(\w+)(?:,\s*#(0x[0-9a-f]+|\d+))?\]"
)
LITERAL = re.compile(r"(\w+),\s*\[pc(?:,\s*#(0x[0-9a-f]+))?\]")
ADD_IMM = re.compile(r"(\w+),\s*(\w+),\s*#(0x[0-9a-f]+|\d+)$")
POOL_ADDR = re.compile(r"@\s*(0x[0-9a-f]+)")
WINDOW = 24  # instructions a tracked literal stays live


def word(data, base, addr):
    off = addr - base
    if 0 <= off <= len(data) - 4:
        return struct.unpack_from("<I", data, off)[0]
    return None


def scan(text, data, base, lo, hi):
    regs = {}  # reg -> (value, stamp, site)
    stamp = 0
    hits = []
    for line in text.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        addr = int(m.group(1), 16)
        mnem, rest = m.group(2), m.group(3)
        operand = rest.split("@")[0].strip()
        stamp += 1
        for r, (_, s, _) in list(regs.items()):
            if stamp - s > WINDOW:
                del regs[r]

        lm = LITERAL.match(operand)
        if mnem.startswith("ldr") and lm:
            pm = POOL_ADDR.search(rest)
            if pm:
                v = word(data, base, int(pm.group(1), 16))
                if v is not None:
                    regs[lm.group(1)] = (v, stamp, addr)
            continue

        am = ADD_IMM.match(operand)
        if mnem.startswith("add") and am:
            dst, src, imm = am.group(1), am.group(2), int(am.group(3), 0)
            if src in regs:
                regs[dst] = (regs[src][0] + imm, stamp, addr)
            else:
                regs.pop(dst, None)
            continue

        sm = STORE.match(mnem + ("\t" + operand if operand else ""))
        if sm:
            basereg = sm.group(5)
            imm = int(sm.group(6), 0) if sm.group(6) else 0
            if basereg in regs:
                tgt = regs[basereg][0] + imm
                if lo <= tgt <= hi:
                    hits.append((addr, basereg, regs[basereg][0], imm, tgt, regs[basereg][2]))
            continue

        dm = re.match(r"(\w+)\s*,", operand)
        if dm and not mnem.startswith(("b", "cb", "cmp", "tst", "push", "pop", "ldm")):
            regs.pop(dm.group(1), None)
    return hits


def self_test():
    """Firmware-free check: hand-encode a tiny Thumb-2 blob, disassemble it with the committed
    thumb-disasm tool, and assert scan() reports exactly the stores we planted. Exercises the three
    real detection paths -- a literal-pool load feeding a `str` at offset 0, a `str` with a #imm
    offset, and an `add rX, rY, #imm` base then a `str` through it -- plus an out-of-range decoy
    that must NOT be reported. No real image, key, or disassembly dump is read: every byte below is
    crafted here to drive the logic (see PUBLISHING-POLICY.md -- this file is graduation-public).
    """
    import tempfile

    base = 0x60000000
    target = 0x20000000  # the global we claim to write; any address const is fine
    decoy = 0x40000000   # a neighbouring load whose store lands out of range
    # 16-bit Thumb T1 encodings, in program order (all little-endian halfwords):
    halfwords = [
        0x4803,  # 60000000  ldr  r0, [pc, #0xc]   -> pool word @ 0x60000010 == target
        0x6001,  # 60000002  str  r1, [r0]         -> target+0           (HIT)
        0x6082,  # 60000004  str  r2, [r0, #0x8]   -> target+8           (HIT)
        0x1D03,  # 60000006  adds r3, r0, #0x4     -> r3 = target+4   (ADD_IMM tracking)
        0x601D,  # 60000008  str  r5, [r3]         -> target+4           (HIT)
        0x4C02,  # 6000000a  ldr  r4, [pc, #0x8]   -> pool word @ 0x60000014 == decoy
        0x6026,  # 6000000c  str  r6, [r4]         -> decoy              (no hit, out of range)
        0xBF00,  # 6000000e  nop                   (pad to 4-align the pool)
    ]
    blob = b"".join(struct.pack("<H", h) for h in halfwords)
    blob += struct.pack("<I", target) + struct.pack("<I", decoy)  # the two literal-pool words

    lo, hi = target, target + 0x10
    with tempfile.TemporaryDirectory() as d:
        img = os.path.join(d, "store_sink_selftest.bin")
        with open(img, "wb") as f:
            f.write(blob)
        text, _ = thumb_disasm.disassemble(img, base)
    hits = scan(text, blob, base, lo, hi)
    got = sorted((h[0], h[4]) for h in hits)
    want = [(0x60000002, 0x20000000), (0x60000004, 0x20000008), (0x60000008, 0x20000004)]
    if got != want:
        print("FAIL store-sink self-test: got=%s want=%s" % (
            [(hex(a), hex(b)) for a, b in got], [(hex(a), hex(b)) for a, b in want]))
        return 1
    print("RESULT store-sink PASS")
    return 0


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    if argv[0] == "--self-test":
        return self_test()
    if argv[0] == "--selftest":
        image, base = argv[1], int(argv[2], 0)
        text, rc = thumb_disasm.disassemble(image, base)
        data = open(image, "rb").read()
        hits = scan(text, data, base, 0x01011200, 0x01011210)
        got = sorted((h[0], h[4]) for h in hits)
        want = [(0x6025D2F4, 0x01011208), (0x6025E39A, 0x01011208),
                (0x6025E39E, 0x01011200), (0x6025E3A6, 0x01011210),
                (0x6025E456, 0x01011200)]
        if got != want:
            print("FAIL got=%s want=%s" % (got, want))
            return 1
        print("PASS store_sink: %d sinks, set-time store at 0x6025D2F4 -> 0x01011208" % len(got))
        return 0
    image, base = argv[0], int(argv[1], 0)
    lo = int(argv[2], 0)
    hi = int(argv[3], 0) if len(argv) > 3 else lo
    text, rc = thumb_disasm.disassemble(image, base)
    data = open(image, "rb").read()
    hits = scan(text, data, base, lo, hi)
    print("store_sink image=%s range=0x%08x-0x%08x hits=%d" % (os.path.basename(image), lo, hi, len(hits)))
    for h in hits:
        print("  store at 0x%08x base=%s(0x%08x)+0x%x -> 0x%08x (literal loaded at 0x%08x)" % h)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
