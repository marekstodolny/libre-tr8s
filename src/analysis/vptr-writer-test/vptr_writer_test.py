#!/usr/bin/env python3
"""vptr_writer_test.py -- prove a periodic CORE1 writer for [0x20091AF8] (LOCAL).

The object-vptr route (fact 1818) needs a 4-byte store of an SRAM fake-vtable
pointer into the RX sink object.  The sink belongs to CORE1: its vptr is written
by the CORE1 constructor and no CORE0 (main-text) periodic site references it.
This tool tests the no-flash writer shape, with the image left stock:

  run (default)   40-byte self-contained stub in the 408-byte zero run
                  0x01132630..0x011327C8; slot-1 stub at 0x01132660.  It writes
                  the fake table itself, so the injector only writes the stub,
                  the slot-1 stub and the vector word 0x0110003C.  The run is
                  xref-clean and no aligned word in the image points at it.
  tail            24-byte writer stub in the vtable tail 0x01137D14 with the
                  slot-1 stub at 0x01137D2C.  Kept as a comparison only: the
                  tail is NOT free - 354 aligned words in the CORE1 images name
                  0x01137D2C and 50 name 0x01137D1C in a 12-byte-stride table at
                  0x6010F914, so those zeros look like shared empty vtables.
  sram            40-byte writer, slot-1 stub and fake table all in CORE1 data
                  RAM (0x20090800/0x20090830/0x20090840).  The only ITCM byte
                  changed is the 4-byte SysTick vector word, so this layout
                  overlaps no ITCM table at all.  Needs SRAM to be executable,
                  which holds while the MPU is off (no MPU write exists in the
                  image).

The writer re-asserts [0x20091AF8]=0x20090800 every SysTick and then tail-calls
the stock SysTick handler 0x0110192C.  The test runs the constructor twice (a
re-init) and checks the next tick restores the fake vptr, then drives the same
RQ1 frame as vptr_hook_test.py and checks the slot-1 stub fires.

Usage:
  python3 vptr_writer_test.py [--cave {tail,run}] [--stub {marker,pass}] [--image PATH]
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
STUB_RT = 0x01137D14          # writer stub / confirmed 32-byte zero vtable tail
SLOT1_RT = 0x01137D2C         # slot-1 stub, last 8 bytes of the same tail (comparison)
SLOT1_RUN = 0x01132660        # slot-1 stub inside the 408-byte run
SRAM_STUB = 0x20090800        # all-SRAM layout: writer body lives in CORE1 data RAM
SRAM_SLOT1 = 0x20090830       # slot-1 stub, same SRAM page
SRAM_TABLE = 0x20090840       # fake vtable, same SRAM page (written by the stub)
C1_SYSTICK = 0x0110192C       # runtime 0x0110192D (vector slot 15)
C1_SYSTICK_VEC = 0x0110003C    # vector table word for slot 15
WRITER_RT = 0x01132630        # 408-byte zero run (comparison variant)
OBJ = 0x20091AF8
SLOT0 = 0x600E9C30
CTOR = 0x600E994E
BOOT_COPY = 0x60001D50
BOOT_STOP = 0x60001D76
CHOKE_RT = 0x0112E6B4
PRE_RT = 0x01113F0C
COMPACT_RT = 0x0110E960
DT_RT = 0x01116244
EMIT_RT = 0x0110F5E8
FAKE_VT = 0x20090800
REAL_VPTR = 0x01137D0C

SLOT1_STUB = {
    "marker": bytes.fromhex("42207047"),                       # movs r0,#0x42 ; bx lr
    "pass": bytes.fromhex("004b1847") + struct.pack("<I", CHOKE_RT | 1),
}


def writer_stub_tail():
    """24-byte writer stub: only re-point the object, then tail-call SysTick.

    Placed at STUB_RT (4-aligned).  PC-relative literal offsets:
    ldr at +0/+2 use base+4, ldr at +6 uses base+8; words at +0x0c/+0x10/+0x14.
    """
    code = b"".join([
        struct.pack("<H", 0x4802),          # ldr r0,[pc,#8]  -> OBJ
        struct.pack("<H", 0x4903),          # ldr r1,[pc,#12] -> FAKE_VT
        struct.pack("<H", 0x6001),          # str r1,[r0]
        struct.pack("<H", 0x4B03),          # ldr r3,[pc,#12] -> SysTick
        struct.pack("<H", 0x4718),          # bx r3
        struct.pack("<H", 0xBF00),          # nop (pad to +0x0c)
    ])
    lits = b"".join(struct.pack("<I", v) for v in (
        OBJ, FAKE_VT, C1_SYSTICK | 1))
    data = code + lits
    assert len(data) == 0x18, len(data)
    return data


def writer_stub_run(slot1):
    """40-byte self-contained stub: fake table + object pointer, then SysTick."""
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


def writer_stub_sram(slot1, table):
    """40-byte self-contained writer that runs from SRAM and writes an SRAM table.

    Same body as writer_stub_run; only the fake-table address moves to SRAM.
    This is the minimal-ITCM layout: the only CORE1 ITCM byte changed is the
    4-byte SysTick vector word.
    """
    code = b"".join([
        struct.pack("<H", 0x4804),          # ldr r0,[pc,#0x10] -> OBJ
        struct.pack("<H", 0x4905),          # ldr r1,[pc,#0x14] -> table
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
        OBJ, table, 0x0110F631, slot1 | 1, C1_SYSTICK | 1))
    data = code + lits
    assert len(data) == 0x28, len(data)
    return data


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


def run_case(image, cave, stub_kind, tmpdir):
    fd, path = tempfile.mkstemp(suffix=".bin", dir=tmpdir)
    os.close(fd)
    with open(path, "wb") as f:
        f.write(image)              # stock image; everything below is runtime writes
    h = Harness(path)
    h.uc.mem_map(BLOB_DST, 0x40000)
    h.uc.mem_map(0x60C00000, 0x140000)
    h.install_stub(BOOT_STOP, "boot-stop", lambda: 0)
    boot = h.call(BOOT_COPY, timeout_ms=30000)

    slot1_addr = {"run": SLOT1_RUN, "sram": SRAM_SLOT1}.get(cave, SLOT1_RT)
    hits = {"stub": 0, "choke": 0}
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

    if cave == "tail":
        # Comparison: writer stub + slot-1 stub in the tail, fake table in SRAM,
        # SysTick vector redirected.  The writer itself only touches [OBJ].
        h.write(STUB_RT, writer_stub_tail())
        h.write(SLOT1_RT, SLOT1_STUB[stub_kind])
        h.write_u32(FAKE_VT, 0x0110F631)
        h.write_u32(FAKE_VT + 4, SLOT1_RT | 1)
        h.write_u32(C1_SYSTICK_VEC, STUB_RT | 1)
        slot1_expected = SLOT1_RT | 1
        vec_expected = STUB_RT | 1
    elif cave == "sram":
        # Minimal-ITCM layout: writer body, slot-1 stub and fake table all in
        # CORE1 data RAM; the only ITCM write is the 4-byte vector word.
        h.write(SRAM_STUB, writer_stub_sram(SRAM_SLOT1 | 1, SRAM_TABLE))
        h.write(SRAM_SLOT1, SLOT1_STUB[stub_kind])
        h.write_u32(C1_SYSTICK_VEC, SRAM_STUB | 1)
        slot1_expected = SRAM_SLOT1 | 1
        vec_expected = SRAM_STUB | 1
    else:
        # Self-contained writer in the 408-byte run; it fills the fake table
        # itself.  The slot-1 stub also lives in the run, not in the tail.
        h.write(WRITER_RT, writer_stub_run(SLOT1_RUN | 1))
        h.write(SLOT1_RUN, SLOT1_STUB[stub_kind])
        h.write_u32(C1_SYSTICK_VEC, WRITER_RT | 1)
        slot1_expected = SLOT1_RUN | 1
        vec_expected = WRITER_RT | 1

    # Stop at the stock handler so the tail branch is observable without running
    # the whole 1 ms body (which needs CORE1 timer tables).
    h.install_stub(C1_SYSTICK, "systick-stop", lambda: 0)
    vec = h.read_u32(C1_SYSTICK_VEC)
    vec_target = vec & ~1

    def tick():
        return h.call(vec_target, timeout_ms=5000)

    ctor1 = h.call(CTOR)
    obj_after_ctor = h.read_u32(OBJ)
    tick1 = tick()
    obj_after_tick1 = h.read_u32(OBJ)
    table_addr = SRAM_TABLE if cave == "sram" else FAKE_VT
    table = [h.read_u32(table_addr), h.read_u32(table_addr + 4)]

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
        "vec": vec,
        "fake_vt": table_addr,
        "ctor1_ok": ctor1.ok,
        "tick1_ok": tick1.ok,
        "ctor2_ok": ctor2.ok,
        "tick2_ok": tick2.ok,
        "obj_after_ctor": obj_after_ctor,
        "obj_after_tick1": obj_after_tick1,
        "obj_after_ctor2": obj_after_ctor2,
        "obj_after_tick2": obj_after_tick2,
        "table": table,
        "slot1": slot1,
        "slot1_expected": slot1_expected,
        "vec_expected": vec_expected,
        "stub_hits": hits["stub"],
        "choke_hits": hits["choke"],
        "dt": [(hex(a), n, b.hex()) for a, n, b in dt],
        "last_ok": last.ok,
        "last_ret": last.ret,
        "last_err": last.error,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cave", choices=("tail", "run", "sram"), default="run")
    ap.add_argument("--stub", choices=("marker", "pass"), default="marker")
    ap.add_argument("--image", default=os.path.join(
        ROOT, "artifacts", "out", "tr8s_sys_v300", "app.arm.bin"))
    args = ap.parse_args()

    image = open(args.image, "rb").read()
    print("image  %s  sha256 %s  size %d" % (
        args.image, hashlib.sha256(image).hexdigest(), len(image)))
    with tempfile.TemporaryDirectory() as td:
        r = run_case(image, args.cave, args.stub, td)

    print("vector 0x0110003c -> 0x%08x" % r["vec"])
    print("ctor    obj 0x%08x (1) -> 0x%08x after tick (1) -> 0x%08x after ctor (2) -> 0x%08x after tick (2)" % (
        r["obj_after_ctor"], r["obj_after_tick1"], r["obj_after_ctor2"], r["obj_after_tick2"]))
    print("table   slot0 0x%08x slot1 0x%08x" % tuple(r["table"]))
    print("patched cave=%s stub=%s slot1=0x%08x choke_hits=%s stub_hits=%s last_ok=%s ret=%s" % (
        args.cave, args.stub, r["slot1"], r["choke_hits"], r["stub_hits"], r["last_ok"], r["last_ret"]))

    ok = True
    ok = ok and r["boot_ok"] and r["ctor1_ok"] and r["tick1_ok"] and r["ctor2_ok"] and r["tick2_ok"]
    ok = ok and r["vec"] == r["vec_expected"]
    ok = ok and r["obj_after_ctor"] == REAL_VPTR
    ok = ok and r["obj_after_tick1"] == r["fake_vt"]
    ok = ok and r["obj_after_ctor2"] == REAL_VPTR
    ok = ok and r["obj_after_tick2"] == r["fake_vt"]
    ok = ok and r["table"] == [0x0110F631, r["slot1_expected"]]
    ok = ok and r["slot1"] == r["slot1_expected"]
    if args.stub == "marker":
        ok = ok and r["stub_hits"] == 1 and r["choke_hits"] == 0
        ok = ok and r["last_ok"] and r["last_ret"] == 0x42
    else:
        ok = ok and r["stub_hits"] == 1 and r["choke_hits"] == 1
        ok = ok and r["last_ok"]
    print("RESULT writer/%s/%s %s" % (args.cave, args.stub, "PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
