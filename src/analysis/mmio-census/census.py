#!/usr/bin/env python3
"""Census of MMIO window references in a raw Thumb-2 image.

Usage: census.py IMAGE BASE_HEX [--window LOW HIGH] [--values] [--raw]

Code-only scan: disassembles the image with the committed `src/analysis/thumb-disasm`
(Thumb triple pinned), then collects every address it can prove is materialised into a
register:
  * `ldr rX,[pc,#imm]` literal-pool loads (the annotated pool address is read from the image)
  * `movw rX,#lo` / `movt rX,#hi` pairs that build a 32-bit constant in one register
and, unless --raw is given, keeps only constants the code then uses as the **base of a memory
access** (directly, or after one `add`/`orr` of an index/offset). A raw whole-image word
histogram is not usable here: Thumb `push {...,lr}` encodings (0x4f......) and every ASCII
string ("NOTA", "AUTO", ...) land in 0x4xxxxxxx, so a whole-image word scan reports thousands
of pages that no instruction ever touches. Requiring the instruction-level load *and* the
subsequent base use removes both classes of false positive.

Hits are binned by 4 KiB page and merged into contiguous blocks. Output is sorted counts plus
addresses only -- no disassembly text -- so it can be hashed and cited. The repository root is
resolved by walking up to the committed `Makefile`, so the tool keeps working unchanged if it
is promoted into `src/analysis/`.
"""
import argparse
import importlib.util
import os
import re
import struct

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


def load_thumb_disasm(root):
    path = os.path.join(root, "src", "analysis", "thumb-disasm", "thumb_disasm.py")
    spec = importlib.util.spec_from_file_location("thumb_disasm", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LINE = re.compile(r"^([0-9a-f]+):\s+(\S+)\s*(.*)$")
POOL = re.compile(r"@\s+0x([0-9a-f]+)")
IMM = re.compile(r"^#0x([0-9a-f]+)$")
REGS = ["r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7",
        "r8", "r9", "r10", "r11", "r12"]


def insns(disasm):
    for raw in disasm.splitlines():
        m = LINE.match(raw)
        if m:
            yield int(m.group(1), 16), m.group(2), m.group(3).strip()


def base_used(regs, following):
    """True if a register in `regs` (or derived through one add/orr) is a memory base."""
    cand = set(regs)
    for _site, mnem, rest in following:
        for r in list(cand):
            if re.search(r"\[" + r + r"(?:[,\]\s]|$)", rest):
                return True
        if mnem.startswith(("add", "adds", "orr", "orrs", "sub", "subs")):
            parts = [p.strip() for p in rest.split(",")]
            if len(parts) >= 3 and parts[0] in REGS:
                if any(p.split()[0] in cand for p in parts[1:]):
                    cand.add(parts[0])
        if mnem.startswith(("b", "pop", "bx", "blx")) and mnem not in ("bfc", "bfi"):
            break
    return False


def parse(disasm, image, base, raw):
    reg_movw = {}
    stream = list(insns(disasm))
    for i, (site, mnem, rest) in enumerate(stream):
        value = how = dst = None
        if mnem.startswith("ldr") and "[pc," in rest:
            pm = POOL.search(rest)
            if pm:
                pool = int(pm.group(1), 16)
                off = pool - base
                if 0 <= off <= len(image) - 4 and off % 4 == 0:
                    value = struct.unpack_from("<I", image, off)[0]
                    how = "ldr"
                    dst = rest.split(",")[0].strip()
        elif mnem.startswith("movw"):
            parts = [p.strip() for p in rest.split(",")]
            if len(parts) >= 2:
                im = IMM.match(parts[1])
                if im:
                    reg_movw[parts[0]] = (int(im.group(1), 16), site)
        elif mnem.startswith("movt"):
            parts = [p.strip() for p in rest.split(",")]
            if len(parts) >= 2:
                im = IMM.match(parts[1])
                if im and parts[0] in reg_movw:
                    lo, _ = reg_movw.pop(parts[0])
                    value = (int(im.group(1), 16) << 16) | lo
                    how = "movw/movt"
                    dst = parts[0]
        if value is None:
            continue
        if raw or (dst and base_used({dst}, stream[i + 1:i + 9])):
            yield site, value, how


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("base")
    ap.add_argument("--window", nargs=2, default=("40000000", "50000000"),
                    metavar=("LOW", "HIGH"))
    ap.add_argument("--values", action="store_true", help="list every distinct value per page")
    ap.add_argument("--raw", action="store_true",
                    help="keep every materialised constant, not just those used as a base")
    args = ap.parse_args()

    base = int(args.base, 16)
    low = int(args.window[0], 16)
    high = int(args.window[1], 16)
    image = open(args.image, "rb").read()
    td = load_thumb_disasm(repo_root())
    disasm, rc = td.disassemble(os.path.abspath(args.image), base)
    if rc != 0:
        raise SystemExit("thumb-disasm failed rc=%d" % rc)

    pages = {}
    for site, value, how in parse(disasm, image, base, args.raw):
        if not (low <= value < high):
            continue
        page = value >> 12
        d = pages.setdefault(page, {"n": 0, "vals": {}})
        d["n"] += 1
        v = d["vals"].setdefault(value, [])
        if len(v) < 4:
            v.append((site, how))

    print("image=%s base=0x%08x window=0x%08x..0x%08x pages=%d hits=%d mode=%s"
          % (os.path.basename(args.image), base, low, high, len(pages),
             sum(d["n"] for d in pages.values()), "raw" if args.raw else "base-use"))
    prev = None
    for page in sorted(pages):
        d = pages[page]
        if prev is not None and page != prev + 1:
            print("--")
        prev = page
        print("0x%08x page hits=%d distinct=%d" % (page << 12, d["n"], len(d["vals"])))
        if args.values:
            for value in sorted(d["vals"]):
                sites = ",".join("%x" % s for s, _ in d["vals"][value])
                ways = "+".join(sorted({w for _, w in d["vals"][value]}))
                print("  0x%08x %s n>=%d sites=%s"
                      % (value, ways, len(d["vals"][value]), sites))


if __name__ == "__main__":
    main()
