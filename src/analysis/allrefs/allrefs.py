#!/usr/bin/env python3
"""allrefs.py -- enumerate every *statically decodable* reference form to one
Thumb-2 address, so "unreferenced" is not claimed from a single scan.

Usage: allrefs.py IMAGE BASE_HEX ADDR_HEX [WINDOW_HEX]

Compared with disasm-xref, this also counts:
  - tail branches: `b` / `b.w` / `b<c>` whose target is ADDR
  - movw/movt pairs: the two halves are tracked per destination register and the
    assembled value is compared with ADDR and ADDR|1 (a pointer built in code,
    which leaves no literal-pool word).
It still cannot resolve `blx rN` / `bx rN` (register value set elsewhere) or a
word stored after an arithmetic transform; near_literals broadens the window.

Reports:
  direct_calls   bl  target == ADDR
  direct_branches b/b.w/b<c> target == ADDR
  literal_hits   u32 word == ADDR or ADDR|1
  near_literals  u32 word in [ADDR-WINDOW, ADDR+WINDOW)
  imm_refs       adr/adr.w/add/add.w printed target == ADDR
  movw_movt      register whose movw+movt assembled to ADDR or ADDR|1

Output is deterministic so stdout can be hashed as an output_digest.
The disassembly printed is firmware-derived; describe it in your own words.
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def _repo_root(start):
    """Walk up to the repo/worktree root, by its committed markers, instead of
    counting '..' from a fixed depth -- so this tool resolves thumb-disasm the
    same whether it runs from local/agents/tools/ or after graduating to
    src/analysis/ (different depths)."""
    d = os.path.abspath(start)
    while d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, "Makefile")) and \
           os.path.isdir(os.path.join(d, "src", "analysis", "thumb-disasm")):
            return d
        d = os.path.dirname(d)
    raise SystemExit("repo root not found above %s" % start)


DISASM_DIR = os.path.join(_repo_root(HERE), "src", "analysis", "thumb-disasm")


def disassemble(image, base):
    sys.path.insert(0, DISASM_DIR)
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
    targets = {addr, addr | 1}

    data = open(image, "rb").read()
    line_re = re.compile(r"^\s*([0-9a-f]{1,8}):\s+(\S+)\s*(.*)$")  # {1,8}: objdump drops leading zeros for low bases (e.g. TCM 0x01xxxxxx -> 7 digits)
    num_re = re.compile(r"0x([0-9a-f]+)")

    calls, branches, imm_refs, mw = [], [], [], []
    regval = {}  # reg -> [value, seen_movw, seen_movt]

    for line in disassemble(image, base).splitlines():
        m = line_re.match(line)
        if not m:
            continue
        a, mn, ops = int(m.group(1), 16), m.group(2), m.group(3)
        if mn == "bl":
            t = re.search(r"0x([0-9a-f]+)", ops)
            if t and int(t.group(1), 16) in targets:
                calls.append(a)
        elif mn.startswith("b") and mn not in ("bic", "bfi", "bfc"):
            t = re.search(r"0x([0-9a-f]+)", ops)
            if t and int(t.group(1), 16) in targets:
                branches.append(a)
        if mn in ("adr", "adr.w", "add", "add.w", "addw"):
            if any(int(x, 16) in targets for x in num_re.findall(ops)):
                imm_refs.append((a, mn))
        if mn in ("movw", "movt"):
            rm = re.match(r"\s*(\w+)", ops)
            im = re.search(r"#(0x[0-9a-f]+|\d+)", ops)
            if not rm or not im:
                continue
            reg = rm.group(1)
            v = int(im.group(1), 0) & 0xFFFF
            st = regval.setdefault(reg, [0, False, False])
            if mn == "movw":
                st[0] = (st[0] & 0xFFFF0000) | v
                st[1] = True
            else:
                st[0] = (st[0] & 0xFFFF) | (v << 16)
                st[2] = True
            if st[1] and st[2] and st[0] in targets:
                mw.append((a, reg, st[0]))
                st[1] = st[2] = False  # consume so later movt reuses don't re-report

    lit = [i for i in range(len(data) - 3)
           if struct.unpack_from("<I", data, i)[0] in targets]
    near = []
    lo, hi = addr - window, addr + window
    for i in range(0, len(data) - 3):
        w = struct.unpack_from("<I", data, i)[0]
        if lo <= w < hi and w not in targets:
            near.append((i, w))

    print("image:%s base:0x%x addr:0x%x window:0x%x" %
          (os.path.basename(image), base, addr, window))
    print("direct_calls:%d" % len(calls))
    for x in calls:
        print("  caller 0x%x" % x)
    print("direct_branches:%d" % len(branches))
    for x in branches:
        print("  at 0x%x" % x)
    print("literal_hits:%d" % len(lit))
    for o in lit:
        print("  at file offset 0x%x value 0x%x" %
              (o, struct.unpack_from("<I", data, o)[0]))
    print("near_literals:%d" % len(near))
    for o, w in near:
        print("  at file offset 0x%x value 0x%x" % (o, w))
    print("imm_refs:%d" % len(imm_refs))
    for a, mn in imm_refs:
        print("  at 0x%x (%s)" % (a, mn))
    print("movw_movt:%d" % len(mw))
    for a, reg, v in mw:
        print("  at 0x%x reg %s value 0x%x" % (a, reg, v))


if __name__ == "__main__":
    main(sys.argv)
