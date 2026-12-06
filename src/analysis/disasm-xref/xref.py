#!/usr/bin/env python3
"""Answer "who references ADDR?" for a Thumb-2 raw image.

Usage: xref.py IMAGE BASE_HEX ADDR_HEX [WINDOW_HEX]

Reports, for one address:
  direct_callers  - every `bl` whose target is ADDR (parsed from a pinned-Triple disassembly)
  literal_hits    - every file offset holding ADDR as a little-endian u32
  near_literals   - every u32 word inside [ADDR-WINDOW, ADDR+WINDOW] (default 0x100)
  imm_refs        - adr / movw+movt / add-pc lines whose printed target is ADDR

This exists because "unreferenced" is usually claimed from one scan. A function can be
reached by a literal pool load, a movw/movt pair, an adr, or a direct branch; each leaves a
different trace. Run all four before calling a routine dead.

Output is deterministic (no temp paths) so stdout can be hashed as an output_digest.
The disassembly it prints is firmware-derived: describe findings in your own words.
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DISASM = os.path.normpath(os.path.join(HERE, "..", "thumb-disasm", "thumb_disasm.py"))


def disassemble(image, base):
    sys.path.insert(0, os.path.dirname(DISASM))
    import thumb_disasm
    out, rc = thumb_disasm.disassemble(image, base)
    if rc != 0:
        raise SystemExit("disassembler failed rc=%d" % rc)
    return out


def main(argv):
    if len(argv) < 4:
        raise SystemExit(__doc__)
    image = argv[1]
    base = int(argv[2], 16)
    addr = int(argv[3], 16)
    window = int(argv[4], 16) if len(argv) > 4 else 0x100
    data = open(image, "rb").read()

    callers = []
    imm_refs = []
    line_re = re.compile(r"^\s*([0-9a-f]{1,8}):\s+(\S+)\s*(.*)$")  # {1,8}: objdump drops leading zeros for low bases (e.g. TCM 0x01xxxxxx -> 7 digits)
    for line in disassemble(image, base).splitlines():
        m = line_re.match(line)
        if not m:
            continue
        a, mn, ops = int(m.group(1), 16), m.group(2), m.group(3)
        if mn == "bl":
            t = re.search(r"0x([0-9a-f]+)", ops)
            if t and int(t.group(1), 16) == addr:
                callers.append(a)
        if mn in ("adr", "adr.w", "add", "add.w"):
            for t in re.findall(r"0x([0-9a-f]+)", ops):
                if int(t, 16) == addr:
                    imm_refs.append((a, mn))

    pat = struct.pack("<I", addr)
    literal = [i for i in range(len(data)) if data.startswith(pat, i)]

    near = []
    lo, hi = addr - window, addr + window
    for i in range(0, len(data) - 3):
        w = struct.unpack_from("<I", data, i)[0]
        if lo <= w < hi:
            near.append((i, w))

    print("image:%s base:0x%x addr:0x%x window:0x%x" % (os.path.basename(image), base, addr, window))
    print("direct_callers:%d" % len(callers))
    for c in callers:
        print("  caller 0x%x" % c)
    print("literal_hits:%d" % len(literal))
    for o in literal:
        print("  at file offset 0x%x" % o)
    print("near_literals:%d" % len(near))
    for o, w in near:
        print("  at file offset 0x%x value 0x%x" % (o, w))
    print("imm_refs:%d" % len(imm_refs))
    for a, mn in imm_refs:
        print("  at 0x%x (%s)" % (a, mn))


if __name__ == "__main__":
    main(sys.argv)
