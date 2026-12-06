#!/usr/bin/env python3
"""flash_vs_runtime.py -- decide the delivery channel for the object-vptr route (LOCAL).

Fact 1958 proved a *runtime* writer: after boot, inject a 24-byte stub into CORE1
ITCM, a slot-1 stub, the SRAM fake table and the SysTick vector word.  That needs a
channel able to write CORE1 ITCM at runtime.

The alternative is to put the SAME bytes in the *file* image so CORE0's boot copy
(0x60001D50) carries them into ITCM.  This tool builds that file-patched ("flash")
variant at both candidate sites and compares it with the recorded runtime result:

  run   file 0x6010CC30 (runtime 0x01132630, 408-byte zero run).  40-byte
        self-contained writer + slot-1 stub at 0x01132660 + vector word; it
        fills the SRAM fake table itself.  Does not touch the staged vtable.
  tail  file 0x60112314 (runtime 0x01137D14, vtable 0x01137D0C tail).  24-byte
        writer + slot-1 stub at 0x01137D2C + vector word; fake table injected
        once into SRAM by the injector (as in fact 1958).

Checks, all mechanical:
  * the boot copy carries the patched bytes verbatim into ITCM;
  * which words of the staged vtable the patch changes (run must be none);
  * CORE1's own scatter-load table: none of its zero-init destinations may
    intersect the site (decoded from __scatterload at 0x01100400);
  * the end-to-end behaviour: ctor -> tick -> ctor -> tick -> RQ1 frame, with
    NO runtime writes at all (the tick stub must still restore the fake vptr).

Usage:
  TR8S_EMU=src/emulator/unicorn-py src/emulator/unicorn-py/.venv/bin/python \\
    -I local/agents/tools/flash-vs-runtime/flash_vs_runtime.py \\
    --image artifacts/out/tr8s_sys_v300/app.arm.bin [--site run|tail] [--stub marker|pass]
"""
import argparse
import hashlib
import os
import struct
import sys
import tempfile

try:
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
except ImportError:
    sys.exit("FATAL: run this with src/emulator/unicorn-py/.venv/bin/python")


def repo_root(start):
    d = os.path.abspath(start)
    while d != os.path.dirname(d):
        if os.path.isfile(os.path.join(d, "Makefile")) and os.path.isfile(os.path.join(d, "AGENTS.md")):
            return d
        d = os.path.dirname(d)
    raise SystemExit("could not find repo root (Makefile + AGENTS.md)")


ROOT = repo_root(os.path.dirname(os.path.abspath(__file__)))
EMU = os.environ.get("TR8S_EMU", os.path.join(ROOT, "src", "emulator", "unicorn-py"))
sys.path.insert(0, EMU)
from harness import Harness  # noqa: E402

IMG_BASE = 0x60000000
BLOB_SRC = 0x600DA600
BLOB_DST = 0x01100000
BLOB_LEN = 0x3BCE8
BOOT_COPY = 0x60001D50
BOOT_STOP = 0x60001D76
C1_SYSTICK = 0x0110192C
C1_SYSTICK_VEC = 0x0110003C
SCATTERLOAD = 0x01100400
OBJ = 0x20091AF8
SLOT0 = 0x600E9C30
CTOR = 0x600E994E
CHOKE_RT = 0x0112E6B4
PRE_RT = 0x01113F0C
COMPACT_RT = 0x0110E960
DT_RT = 0x01116244
EMIT_RT = 0x0110F5E8
FAKE_VT = 0x20090800
REAL_VPTR = 0x01137D0C
VTABLE_RT = 0x01137D0C           # shared vtable: slot0, slot1, then the tail
VTABLE_SPAN = 0x34               # 0x01137D0C..0x01137D40

SITES = {
    "run": {"stub": 0x01132630, "slot1": 0x01132660},
    "tail": {"stub": 0x01137D14, "slot1": 0x01137D2C},
    # Minimal file-only design: a 2-entry table + stub inside the same zero run,
    # and the constructor's own vptr literal (file 0x600E999C) re-pointed at it.
    # No tick hook, no SRAM table, no runtime store of its own.
    "ctorlit": {"stub": 0x01132630, "slot1": 0x01132638},
}
CTOR_LIT = 0x0110F39C             # ctor pool word that holds the real vptr 0x01137D0C
# Function pointers named by the scatter table: 0x0110043C/0x011004A0 copy,
# 0x011004BC zero-inits its destination (disasm: movs r2,#0 / movs r3,#0 loop).
SCATTER_ZEROINIT = 0x011004BC

SLOT1_STUB = {
    "marker": bytes.fromhex("42207047"),                       # movs r0,#0x42 ; bx lr
    "pass": bytes.fromhex("004b1847") + struct.pack("<I", CHOKE_RT | 1),
}


def writer_stub_tail():
    """24-byte writer: re-point the object, then tail-call the stock SysTick."""
    code = b"".join([
        struct.pack("<H", 0x4802),          # ldr r0,[pc,#8]  -> OBJ
        struct.pack("<H", 0x4903),          # ldr r1,[pc,#12] -> FAKE_VT
        struct.pack("<H", 0x6001),          # str r1,[r0]
        struct.pack("<H", 0x4B03),          # ldr r3,[pc,#12] -> SysTick
        struct.pack("<H", 0x4718),          # bx r3
        struct.pack("<H", 0xBF00),          # nop (pad to +0x0c)
    ])
    lits = b"".join(struct.pack("<I", v) for v in (OBJ, FAKE_VT, C1_SYSTICK | 1))
    data = code + lits
    assert len(data) == 0x18, len(data)
    return data


def writer_stub_run(slot1):
    """40-byte self-contained writer: fake table + object pointer, then SysTick."""
    code = b"".join([
        struct.pack("<H", 0x4804),          # ldr r0,[pc,#0x10] -> OBJ
        struct.pack("<H", 0x4905),          # ldr r1,[pc,#0x14] -> FAKE_VT
        struct.pack("<H", 0x4A05),          # ldr r2,[pc,#0x14] -> slot0
        struct.pack("<H", 0x600A),          # str r2,[r1]
        struct.pack("<H", 0x4A05),          # ldr r2,[pc,#0x14] -> slot1
        struct.pack("<H", 0x604A),          # str r2,[r1,#4]
        struct.pack("<H", 0x6001),          # str r1,[r0]
        struct.pack("<H", 0x4B05),          # ldr r3,[pc,#0x14] -> SysTick
        struct.pack("<H", 0x4718),          # bx r3
        struct.pack("<H", 0xBF00),          # nop (pad)
    ])
    lits = b"".join(struct.pack("<I", v) for v in (
        OBJ, FAKE_VT, 0x0110F631, slot1 | 1, C1_SYSTICK | 1))
    data = code + lits
    assert len(data) == 0x28, len(data)
    return data


def file_off(rt_addr):
    """Runtime ITCM address -> byte offset in app.arm.bin (file addr = device - base)."""
    assert BLOB_DST <= rt_addr < BLOB_DST + BLOB_LEN, hex(rt_addr)
    return BLOB_SRC - IMG_BASE + (rt_addr - BLOB_DST)


def diff_runs(a, b):
    """(count, runs) of differing byte ranges.  runs = [(start, len)]."""
    runs, start, n = [], None, 0
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            n += 1
            if start is None:
                start = i
        elif start is not None:
            runs.append((start, i - start))
            start = None
    if start is not None:
        runs.append((start, min(len(a), len(b)) - start))
    return n, runs


def patched_image(stock, site, stub_kind):
    img = bytearray(stock)
    patches = []
    s = SITES[site]
    if site == "ctorlit":
        table = struct.pack("<II", 0x0110F631, s["slot1"] | 1)
        patches.append((s["stub"], table + SLOT1_STUB[stub_kind], "2-entry table + slot-1 stub"))
        patches.append((CTOR_LIT, struct.pack("<I", s["stub"]), "ctor vptr literal"))
    elif site == "run":
        payload = writer_stub_run(s["slot1"] | 1)
        patches.append((s["stub"], payload, "writer stub (fills SRAM table)"))
        patches.append((s["slot1"], SLOT1_STUB[stub_kind], "slot-1 stub"))
        patches.append((C1_SYSTICK_VEC, struct.pack("<I", s["stub"] | 1), "SysTick vector word"))
    else:
        patches.append((s["stub"], writer_stub_tail(), "writer stub"))
        patches.append((s["slot1"], SLOT1_STUB[stub_kind], "slot-1 stub"))
        patches.append((C1_SYSTICK_VEC, struct.pack("<I", s["stub"] | 1), "SysTick vector word"))
    for rt, data, what in patches:
        o = file_off(rt)
        img[o:o + len(data)] = data
    return bytes(img), patches


def scatter_regions(stock):
    """Decode CORE1 __scatterload's region table from the image bytes.

    __main at 0x01100400: `adr r0,#imm` (halfword at 0x01100408) points at two
    table-relative offsets; each descriptor is {src, dst, size, init_fn}.
    """
    o = file_off(0x01100408)
    hw = struct.unpack_from("<H", stock, o)[0]
    if hw & 0xF800 != 0xA000:
        raise SystemExit("unexpected __scatterload prologue 0x%04x" % hw)
    imm8 = hw & 0xFF
    tbl_rt = ((0x01100408 + 4) & ~3) + imm8 * 4
    t = file_off(tbl_rt)
    begin, end = struct.unpack_from("<II", stock, t)
    start, stop = tbl_rt + begin, tbl_rt + end
    regions = []
    o = file_off(start)
    for _ in range((stop - start) // 16):
        src, dst, size, fn = struct.unpack_from("<IIII", stock, o)
        regions.append((src, dst, size, fn))
        o += 16
    return tbl_rt, regions


def covers(dst, size, addr):
    return dst <= addr < dst + size


def rq1_frame():
    addr = bytes([0x10, 0x00, 0x00, 0x00])
    chk = (0x80 - (sum(addr) & 0x7F)) & 0x7F
    return bytes.fromhex("f0411000000045") + bytes([0x11]) + addr + bytes([chk, 0xF7])


def cin_packets(frame):
    out = []
    n = len(frame)
    for i in range(0, n, 3):
        chunk = frame[i:i + 3]
        cin = 4 if i + 3 < n else {1: 5, 2: 6, 3: 7}[len(chunk)]
        b = list(chunk) + [0] * (3 - len(chunk))
        out.append(cin | (b[0] << 8) | (b[1] << 16) | (b[2] << 24))
    return out


def run_case(image_bytes, stock, site, stub_kind, tmpdir):
    EXPECT_STUB = {
        "run": writer_stub_run(SITES["run"]["slot1"] | 1),
        "tail": writer_stub_tail(),
        "ctorlit": struct.pack("<II", 0x0110F631, SITES["ctorlit"]["slot1"] | 1)
        + SLOT1_STUB[stub_kind],
    }
    s = SITES[site]
    fd, path = tempfile.mkstemp(suffix=".bin", dir=tmpdir)
    os.close(fd)
    with open(path, "wb") as f:
        f.write(image_bytes)
    h = Harness(path)
    h.uc.mem_map(BLOB_DST, 0x40000)
    h.uc.mem_map(0x60C00000, 0x140000)

    # Pristine stock ITCM for the "untouched" comparison.
    stock_itcm = bytearray(BLOB_LEN)
    stock_itcm[:] = stock[BLOB_SRC - IMG_BASE:BLOB_SRC - IMG_BASE + BLOB_LEN]

    h.install_stub(BOOT_STOP, "boot-stop", lambda: 0)
    boot = h.call(BOOT_COPY, timeout_ms=30000)

    stub_bytes = h.read(s["stub"], len(EXPECT_STUB[site]))
    slot1_bytes = h.read(s["slot1"], len(SLOT1_STUB[stub_kind]))
    vec = h.read_u32(C1_SYSTICK_VEC)
    live_vtable = bytes(h.read(VTABLE_RT, VTABLE_SPAN))
    stock_vtable = bytes(stock_itcm[VTABLE_RT - BLOB_DST:VTABLE_RT - BLOB_DST + VTABLE_SPAN])
    vt_changed = [(i // 4, struct.unpack_from("<I", live_vtable, i)[0])
                  for i in range(0, VTABLE_SPAN, 4)
                  if live_vtable[i:i + 4] != stock_vtable[i:i + 4]]

    hits = {"stub": 0, "choke": 0}
    slot1_addr = s["slot1"]

    def code_hook(uc, address, size, ud):
        if (address & ~1) == slot1_addr:
            hits["stub"] += 1
        elif (address & ~1) == CHOKE_RT:
            hits["choke"] += 1
    h.uc.hook_add(UC_HOOK_CODE, code_hook, begin=slot1_addr, end=slot1_addr + 6)
    h.uc.hook_add(UC_HOOK_CODE, code_hook, begin=CHOKE_RT, end=CHOKE_RT + 2)

    dt = []
    def dt_stub():
        r0, r1 = h.reg(UC_ARM_REG_R0), h.reg(UC_ARM_REG_R1)
        dt.append((r0, r1, bytes(h.read(r0, r1))))
        return 0
    h.install_stub(PRE_RT, "pre", lambda: 0)
    h.install_stub(COMPACT_RT, "compact", lambda: 0)
    h.install_stub(DT_RT, "dt", dt_stub)
    h.install_stub(EMIT_RT, "emit", lambda: 0)
    h.install_stub(C1_SYSTICK, "systick-stop", lambda: 0)

    vec_target = vec & ~1

    def tick():
        return h.call(vec_target, timeout_ms=5000)

    table_at = s["stub"] if site == "ctorlit" else FAKE_VT
    ctor1 = h.call(CTOR)
    obj_after_ctor = h.read_u32(OBJ)
    if site == "ctorlit":
        tick1 = ctor1                   # no tick hook in this design
        obj_after_tick1 = obj_after_ctor
        table = [h.read_u32(table_at), h.read_u32(table_at + 4)]
        ctor2 = h.call(CTOR)
        obj_after_ctor2 = h.read_u32(OBJ)
        tick2 = ctor2
        obj_after_tick2 = obj_after_ctor2
    else:
        tick1 = tick()
        obj_after_tick1 = h.read_u32(OBJ)
        table = [h.read_u32(table_at), h.read_u32(table_at + 4)]
        ctor2 = h.call(CTOR)
        obj_after_ctor2 = h.read_u32(OBJ)
        tick2 = tick()
        obj_after_tick2 = h.read_u32(OBJ)

    frame = rq1_frame()
    results = [h.call(SLOT0, args=(OBJ, w), timeout_ms=10000) for w in cin_packets(frame)]
    last = results[-1]
    slot1 = h.read_u32(h.read_u32(OBJ) + 4)
    return {
        "boot_ok": boot.ok,
        "stub_carried": stub_bytes == EXPECT_STUB[site],
        "slot1_carried": slot1_bytes == SLOT1_STUB[stub_kind],
        "vec": vec,
        "vec_expected": 0x0110192D if site == "ctorlit" else s["stub"] | 1,
        "vtable_changed_words": vt_changed,
        "ctor1_ok": ctor1.ok, "tick1_ok": tick1.ok,
        "ctor2_ok": ctor2.ok, "tick2_ok": tick2.ok,
        "obj_after_ctor": obj_after_ctor,
        "obj_after_tick1": obj_after_tick1,
        "obj_after_ctor2": obj_after_ctor2,
        "obj_after_tick2": obj_after_tick2,
        "table": table,
        "slot1": slot1,
        "slot1_expected": s["slot1"] | 1,
        "stub_hits": hits["stub"],
        "choke_hits": hits["choke"],
        "last_ok": last.ok,
        "last_ret": last.ret,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", choices=("run", "tail", "ctorlit"), default="run")
    ap.add_argument("--stub", choices=("marker", "pass"), default="marker")
    ap.add_argument("--image", default=os.path.join(
        ROOT, "artifacts", "out", "tr8s_sys_v300", "app.arm.bin"))
    args = ap.parse_args()
    if not os.path.isfile(args.image):
        sys.exit("no image at %s (pass --image)" % args.image)

    stock = open(args.image, "rb").read()
    print("image  %s  sha256 %s  size %d" % (
        args.image, hashlib.sha256(stock).hexdigest(), len(stock)))

    tbl, regions = scatter_regions(stock)
    print("scatter table 0x%08x  %d regions" % (tbl, len(regions)))
    zero = [(d, s) for (_src, d, s, fn) in regions if fn == SCATTER_ZEROINIT]
    for d, s in zero:
        print("  zero-init 0x%08x..0x%08x" % (d, d + s))

    s = SITES[args.site]
    img, patches = patched_image(stock, args.site, args.stub)
    n, runs = diff_runs(stock, img)
    print("site %s  stub 0x%08x  file diff %d bytes in %d run(s): %s" % (
        args.site, s["stub"], n, len(runs),
        " ".join("[0x%x,0x%x)" % (a, a + l) for a, l in runs)))
    for rt, data, what in patches:
        print("  patch 0x%08x (file 0x%x) %2d bytes  %s" % (
            rt, file_off(rt), len(data), what))
    bad = [(d, sz) for d, sz in zero if covers(d, sz, s["stub"]) or covers(d, sz, s["slot1"])]
    print("  zero-init destination covers site: %s" % ("YES %s" % bad if bad else "no"))
    for d, sz in zero:
        if covers(d, sz, FAKE_VT):
            print("  note: SRAM fake table 0x%08x lies in zero-init 0x%08x..0x%08x" % (
                FAKE_VT, d, d + sz))

    with tempfile.TemporaryDirectory() as td:
        r = run_case(img, stock, args.site, args.stub, td)

    print("boot=%s stub_carried=%s slot1_carried=%s vector=0x%08x (want 0x%08x)" % (
        r["boot_ok"], r["stub_carried"], r["slot1_carried"], r["vec"], r["vec_expected"]))
    print("staged vtable words changed: %s" % (
        "none" if not r["vtable_changed_words"] else
        " ".join("slot%d+0x%x=0x%08x" % (i, i * 4, v) for i, v in r["vtable_changed_words"])))
    print("ctor    obj 0x%08x (1) -> 0x%08x tick (1) -> 0x%08x ctor (2) -> 0x%08x tick (2)" % (
        r["obj_after_ctor"], r["obj_after_tick1"],
        r["obj_after_ctor2"], r["obj_after_tick2"]))
    print("table   slot0 0x%08x slot1 0x%08x" % tuple(r["table"]))
    print("dispatch slot1=0x%08x stub_hits=%d choke_hits=%d last_ok=%s ret=%s" % (
        r["slot1"], r["stub_hits"], r["choke_hits"], r["last_ok"], r["last_ret"]))

    if args.site == "ctorlit":
        want = [0x01132630] * 4
    else:
        want = [REAL_VPTR, FAKE_VT, REAL_VPTR, FAKE_VT]
    ok = (r["boot_ok"] and r["stub_carried"] and r["slot1_carried"]
          and r["vec"] == r["vec_expected"]
          and r["ctor1_ok"] and r["tick1_ok"] and r["ctor2_ok"] and r["tick2_ok"]
          and [r["obj_after_ctor"], r["obj_after_tick1"],
               r["obj_after_ctor2"], r["obj_after_tick2"]] == want
          and r["table"] == [0x0110F631, r["slot1_expected"]]
          and r["slot1"] == r["slot1_expected"]
          and not bad)
    if args.stub == "marker":
        ok = ok and r["stub_hits"] == 1 and r["choke_hits"] == 0 and r["last_ok"] and r["last_ret"] == 0x42
    else:
        ok = ok and r["stub_hits"] == 1 and r["choke_hits"] == 1 and r["last_ok"]
    touch = "vtable-touched" if r["vtable_changed_words"] else "vtable-untouched"
    print("RESULT flash/%s/%s %s %s" % (args.site, args.stub, touch, "PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
