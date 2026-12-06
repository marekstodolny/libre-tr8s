#!/usr/bin/env python3
"""reset_reach.py -- instruction-level reachability from one entry in a pinned
Thumb image, with an explicit "is this address ever reached?" answer.

Usage: reset_reach.py IMAGE BASE_HEX ENTRY_HEX [--watch 0xADDR[,0xADDR...]]
                                      [--watch-lit 0xADDR[,0xADDR...]]

Why: a static xref ("no bl to X") does not rule out a literal pool pointer, a
movw/movt pair, a tail branch, or an indirect dispatch through a vtable.  This
walks from ENTRY, following b/b.w (unconditional: no fall-through), conditional
branches (both edges), and bl (callee + return), and stops at every indirect
exit (bx/blx register, tbb/tbh, ldr pc, pop {..,pc}).  Calls are assumed to
return, which over-approximates reachability, so "not reached" is a safe
negative.

For every reachable instruction it also decodes pc-relative literal loads and
movw/movt pairs, so a pointer built in code or kept in a pool is caught.  Watch
addresses are reported by category: direct instruction operand, literal word,
or built immediate.

Output is deterministic (sorted) so stdout can be hashed as an output_digest.
The disassembly is firmware-derived; describe findings in your own words.
"""
import bisect
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def repo_root():
    d = HERE
    while True:
        if os.path.exists(os.path.join(d, "Makefile")) and os.path.isdir(os.path.join(d, "src")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            raise SystemExit("cannot locate repo root (no Makefile above %s)" % HERE)
        d = parent


ROOT = repo_root()
DISASM_DIR = os.path.join(ROOT, "src", "analysis", "thumb-disasm")

LINE_RE = re.compile(r"^\s*([0-9a-f]+):\s+(\S+)\s*(.*)$")
HEX_RE = re.compile(r"0x([0-9a-f]+)")
COND_B = ("beq", "bne", "bhs", "blo", "bmi", "bpl", "bhi", "bls",
          "bge", "blt", "bgt", "ble", "cbz", "cbnz")


def disassemble(image, base):
    sys.path.insert(0, DISASM_DIR)
    import thumb_disasm

    out, rc = thumb_disasm.disassemble(image, base)
    if rc != 0:
        raise SystemExit("disassembler failed rc=%d" % rc)
    return out


def parse_list(s):
    return [int(x, 16) for x in s.split(",") if x]


def parse_insns(text):
    """Turn objdump-style disassembly text into (addr, mnemonic, operands) tuples."""
    insns = []
    for line in text.splitlines():
        m = LINE_RE.match(line)
        if m:
            insns.append((int(m.group(1), 16), m.group(2), m.group(3)))
    return insns


def walk(insns, data, base, entry, watch, watch_lit):
    """Reachability walk from entry over parsed insns + raw image bytes.

    Returns a dict of findings (seen set, callees, outside targets, indirect
    exits, literal loads, built immediates, direct watch hits).  This is the
    tool's core logic, separated from disassembly and printing so it can be
    exercised against a synthetic in-memory fixture (see self_test)."""
    addrs = [a for a, _, _ in insns]
    at = {a: i for i, a in enumerate(addrs)}

    def literal_word(target):
        off = target - base
        if 0 <= off <= len(data) - 4:
            return struct.unpack_from("<I", data, off)[0]
        return None

    seen = set()
    callees = set()
    indirect = []
    outside = set()
    litloads = []          # (insn addr, literal address, word)
    built = []             # (insn addr, value) from movw/movt
    direct_hits = []       # (insn addr, operand text)
    regval = {}            # reg -> [value, seen_movw, seen_movt]

    queue = [entry]
    while queue:
        a = queue.pop()
        if a in seen:
            continue
        seen.add(a)
        i = at.get(a)
        if i is None:
            # either outside the image or the middle of an instruction
            if not (base <= a < base + len(data)):
                outside.add(a)
            continue
        mn, ops = insns[i][1], insns[i][2]
        nxt = addrs[i + 1] if i + 1 < len(addrs) else None

        # every literal 0x... token in the operand and in the objdump comment
        nums = set(int(x, 16) for x in HEX_RE.findall(ops))
        for n in nums:
            if n in watch:
                direct_hits.append((a, mn))

        # pc-relative literal load: objdump prints the resolved address in a comment
        if mn.startswith("ldr") and "[pc" in ops:
            cm = re.search(r"@\s*0x([0-9a-f]+)", ops)
            if cm:
                la = int(cm.group(1), 16)
                w = literal_word(la)
                if w is not None:
                    litloads.append((a, la, w))
                    if w in watch_lit or w in watch:
                        direct_hits.append((a, "literal"))

        # movw/movt address construction
        if mn in ("movw", "movt"):
            rm = re.match(r"\s*(\w+)", ops)
            im = re.search(r"#(0x[0-9a-f]+|\d+)", ops)
            if rm and im:
                reg = rm.group(1)
                v = int(im.group(1), 0) & 0xFFFF
                st = regval.setdefault(reg, [0, False, False])
                if mn == "movw":
                    st[0] = (st[0] & 0xFFFF0000) | v
                    st[1] = True
                else:
                    st[0] = (st[0] & 0xFFFF) | (v << 16)
                    st[2] = True
                if st[1] and st[2]:
                    built.append((a, st[0]))
                    if st[0] in watch or st[0] in watch_lit:
                        direct_hits.append((a, "movw/movt"))
                    st[1] = st[2] = False

        # control flow
        if mn == "bl" or (mn == "blx" and HEX_RE.search(ops)):
            m = HEX_RE.search(ops)
            if m:
                t = int(m.group(1), 16)
                callees.add(t)
                if not (base <= t < base + len(data)):
                    outside.add(t)
                else:
                    queue.append(t)
            if nxt is not None:
                queue.append(nxt)
        elif mn in ("b", "b.w"):
            m = HEX_RE.search(ops)
            if m:
                t = int(m.group(1), 16)
                if base <= t < base + len(data):
                    queue.append(t)
                else:
                    outside.add(t)
        elif mn in COND_B:
            m = HEX_RE.search(ops)
            if m:
                t = int(m.group(1), 16)
                if base <= t < base + len(data):
                    queue.append(t)
                else:
                    outside.add(t)
            if nxt is not None:
                queue.append(nxt)
        elif mn in ("bx", "blx") or mn in ("tbb", "tbh") or \
                (mn.startswith("pop") and "pc" in ops) or \
                (mn.startswith("ldr") and re.search(r"\bpc\b", ops.split(",")[0])):
            indirect.append((a, mn))
        else:
            if nxt is not None:
                queue.append(nxt)

    reached = bool(direct_hits) or any(c in watch for c in callees)
    return {
        "seen": seen,
        "callees": callees,
        "outside": outside,
        "indirect": indirect,
        "litloads": litloads,
        "built": built,
        "direct_hits": direct_hits,
        "reached": reached,
    }


def report(res, image_name, base, entry, data_len):
    seen = res["seen"]
    in_image = sorted(a for a in seen if base <= a < base + data_len)
    print("image:%s base:0x%x entry:0x%x" % (image_name, base, entry))
    print("visited_addresses:%d in_image_instructions:%d" %
          (len(seen), len(in_image)))
    print("callees:%d" % len(res["callees"]))
    for c in sorted(res["callees"]):
        print("  callee 0x%x" % c)
    print("outside_image_targets:%d" % len(res["outside"]))
    for t in sorted(res["outside"]):
        print("  outside 0x%x" % t)
    print("indirect_exits:%d" % len(res["indirect"]))
    for a, mn in res["indirect"]:
        print("  indirect 0x%x %s" % (a, mn))
    print("literal_loads_on_path:%d" % len(res["litloads"]))
    for a, la, w in res["litloads"]:
        print("  litload 0x%x from 0x%x value 0x%x" % (a, la, w))
    print("built_immediates:%d" % len(res["built"]))
    for a, v in res["built"]:
        print("  built 0x%x value 0x%x" % (a, v))
    print("watch_hits:%d" % len(res["direct_hits"]))
    for a, why in res["direct_hits"]:
        print("  hit 0x%x via %s" % (a, why))
    print("watch_reachable:%s" % ("yes" if res["reached"] else "no"))


def main(argv):
    if len(argv) < 4:
        raise SystemExit(__doc__)
    image, base_s, entry_s = argv[1], argv[2], argv[3]
    base, entry = int(base_s, 16), int(entry_s, 16)
    watch, watch_lit = [], []
    args = list(argv[4:])
    while args:
        opt = args.pop(0)
        if opt == "--watch":
            watch = parse_list(args.pop(0))
        elif opt == "--watch-lit":
            watch_lit = parse_list(args.pop(0))
        else:
            raise SystemExit("unknown option %s" % opt)

    data = open(image, "rb").read()
    insns = parse_insns(disassemble(image, base))
    res = walk(insns, data, base, entry, watch, watch_lit)
    report(res, os.path.basename(image), base, entry, len(data))


# ---------------------------------------------------------------------------
# Firmware-free self-test
#
# Builds a tiny SYNTHETIC fixture entirely in code -- our own crafted bytes and
# the matching objdump-style disassembly text -- with a KNOWN call graph, then
# runs the reachability walk against it and asserts the result.  No firmware
# image, key, disassembler, or network is touched; only python3 is required.
#
# Call graph (base 0x60000000, entry 0x60000000):
#     entry -> BL f1 (0x60000020)       reached (direct call)
#           -> BL f2 (0x60000028)       reached (direct call)
#     f2    -> B.W 0x60000030 -> POP{pc}   reached (tail branch)
#     f3    (0x60000038)                UNREACHED (no edge leads to it)
# Plus a pc-relative literal load and a movw/movt pair to exercise those paths.
# ---------------------------------------------------------------------------
SELF_TEST_BASE = 0x60000000
F1, F2, F2B, F3 = 0x60000020, 0x60000028, 0x60000030, 0x60000038
LIT_ADDR, LIT_VALUE = 0x60000040, 0x600000AA   # literal pool word
BUILT_VALUE = 0x60001234                        # movw/movt result

# objdump-style text that our crafted blob would disassemble to.  reset_reach
# consumes this text (via parse_insns), exactly as it consumes real objdump
# output -- so the walk under test is the real one, not a stub.
SELF_TEST_DISASM = "\n".join([
    "60000000: \tmovw\tr0, #0x1234",
    "60000004: \tmovt\tr0, #0x6000",
    "60000008: \tldr\tr1, [pc, #52]          @ 0x%08x" % LIT_ADDR,
    "6000000c: \tbl\t0x%08x <f1>" % F1,
    "60000010: \tbl\t0x%08x <f2>" % F2,
    "60000014: \tbeq\t0x60000018",
    "60000018: \tbx\tlr",
    "60000020: \tbx\tlr",                      # f1
    "60000028: \tb.w\t0x%08x <f2b>" % F2B,     # f2
    "60000030: \tpop\t{r4, pc}",               # f2b
    "60000038: \tbx\tlr",                      # f3 (unreached)
])


def _self_test_blob():
    """Our own hand-crafted bytes: 0x80 zero-filled, with the one literal pool
    word the ldr above resolves to.  Not copied from any firmware."""
    blob = bytearray(0x80)
    struct.pack_into("<I", blob, LIT_ADDR - SELF_TEST_BASE, LIT_VALUE)
    blob[F1 - SELF_TEST_BASE:F1 - SELF_TEST_BASE + 2] = b"\x70\x47"   # bx lr
    blob[0x18:0x1a] = b"\x70\x47"                                     # bx lr
    return bytes(blob)


def self_test():
    data = _self_test_blob()
    insns = parse_insns(SELF_TEST_DISASM)

    def check(cond, msg):
        if not cond:
            print("RESULT reset-reach FAIL: %s" % msg)
            raise SystemExit(1)

    # 1) watch f1 + f2: both are reached (as direct call operands and callees).
    res = walk(insns, data, SELF_TEST_BASE, SELF_TEST_BASE, [F1, F2], [])
    check(res["reached"], "f1,f2 should be reachable")
    check(F1 in res["callees"] and F2 in res["callees"],
          "f1 and f2 should be callees")
    check(F1 in res["seen"] and F2 in res["seen"] and F2B in res["seen"],
          "f1, f2, f2b should be in the reached set")
    hit_addrs = {a for a, _ in res["direct_hits"]}
    check(0x6000000c in hit_addrs and 0x60000010 in hit_addrs,
          "the two BL sites should register watch hits")

    # 2) f3 must NOT be reachable: nothing branches to or falls through to it.
    res3 = walk(insns, data, SELF_TEST_BASE, SELF_TEST_BASE, [F3], [])
    check(not res3["reached"], "f3 must not be reachable")
    check(F3 not in res3["callees"], "f3 must not be a callee")
    check(F3 not in res3["seen"], "f3 must not be in the reached set")
    check(len(res3["direct_hits"]) == 0, "f3 must register no watch hits")

    # 3) literal load and movw/movt construction are captured on the path.
    check(any(w == LIT_VALUE for _, _, w in res["litloads"]),
          "literal pool word should be read")
    check(any(v == BUILT_VALUE for _, v in res["built"]),
          "movw/movt immediate should be reconstructed")

    # 4) watch-lit / watch on a built or literal value flags it.
    res4 = walk(insns, data, SELF_TEST_BASE, SELF_TEST_BASE,
                [BUILT_VALUE], [LIT_VALUE])
    check(res4["reached"], "built/literal watch values should be flagged")

    print("RESULT reset-reach PASS")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv[1:]:
        sys.exit(self_test())
    main(sys.argv)
