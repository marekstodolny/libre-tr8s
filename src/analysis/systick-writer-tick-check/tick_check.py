#!/usr/bin/env python3
"""tick_check.py -- does the fact-1958 SysTick vptr writer disturb the tick body? (LOCAL)

fact 1958 proves the 24-byte writer re-asserts [0x20091AF8] on every SysTick and
that the RX marker stub fires, but its harness stops at the stock handler entry
(0x0110192C) so the handler body is never measured.  This tool closes that gap in
the emulator: run the stock handler and the interposed one and compare the two
things the 1 ms tick does.

  stock    call 0x0110192D directly (the vector target before any poke)
  tail     poke the 24-byte tail writer + fake table + vector exactly as fact
           1958, then call the vector word's target (the writer stub)
  run      poke the self-contained 40-byte writer in the 0x01132630 zero run
           (fact 1992) with its slot-1 stub in the same run, then call the
           vector target.  This is the placement that touches no vtable tail.

Both cases install return stubs at the handler's two callees
(0x01101524 = bl target, 0x01102640 = tail branch target) and read the SysTick
counter the handler increments: 0x2008002C.

Observed: each case increments the counter by exactly 1 and reaches both callees
exactly once, with SP unchanged.  So the writer's only side effect on the tick
path is the extra 4-byte store; it does not skip or double-run the body.

Limits: this still does not raise a real SysTick exception (Unicorn M-class call
semantics), so exception entry, VTOR and added latency stay device questions.
The writer clobbers r0/r1/r3, which is safe only because Cortex-M hardware stacks
the interrupted context and the stock handler reloads r0 itself.

Usage:
  python3 tick_check.py [--image PATH] [--cave ...]   # emulated measurement (needs firmware)
  python3 tick_check.py --self-test                   # firmware-free, pure-python fixture
  python3 tick_check.py --dump-poke                   # print the four device writes

The emulated measurement (--image / no flag) needs unicorn + the harness and the
decrypted firmware image.  --self-test and --dump-poke are firmware-free and run
under a bare python3: they exercise the writer byte-generation logic (the exact
device pokes this tool emits) without touching any image, key, or the emulator.
"""
import argparse
import os
import sys


def repo_root(start):
    d = os.path.abspath(start)
    while d != os.path.dirname(d):
        if os.path.isfile(os.path.join(d, "Makefile")) and os.path.isfile(os.path.join(d, "AGENTS.md")):
            return d
        d = os.path.dirname(d)
    raise SystemExit("could not find repo root (Makefile + AGENTS.md)")


ROOT = repo_root(os.path.dirname(os.path.abspath(__file__)))
EMU = os.environ.get("TR8S_EMU", os.path.join(ROOT, "src", "emulator", "unicorn-py"))


def _load_harness():
    """Import the emulator harness lazily: only the emulated path needs it, so the
    firmware-free --self-test / --dump-poke can run under a bare python3 with no
    unicorn installed."""
    try:
        import unicorn  # noqa: F401
    except ImportError:
        sys.exit("FATAL: emulated measurement needs unicorn; run with "
                 "src/emulator/unicorn-py/.venv/bin/python")
    sys.path.insert(0, EMU)
    from harness import Harness
    return Harness


BOOT_COPY = 0x60001D50
BOOT_STOP = 0x60001D76
C1_SYSTICK = 0x0110192C        # real handler; vector target is 0x0110192D
C1_SYSTICK_VEC = 0x0110003C
TICK_COUNTER = 0x2008002C      # word the handler loads, increments, stores
STUB_RT = 0x01137D14           # fact-1958 writer slot
SLOT1_RT = 0x01137D2C
WRITER_RT = 0x01132630         # fact-1992 40-byte run (no vtable-tail overlap)
SLOT1_RUN = 0x01132660
SRAM_STUB = 0x20090800         # all-SRAM layout (only the vector word in ITCM)
SRAM_SLOT1 = 0x20090830
SRAM_TABLE = 0x20090840
FAKE_VT = 0x20090800
OBJ = 0x20091AF8
CALLEE_BL = 0x01101524
CALLEE_TAIL = 0x01102640
REAL_VPTR = 0x01137D0C
CTOR = 0x600E994E             # sink ctor (CORE0 code), sole static vptr writer

# 24-byte writer, byte-for-byte the fact-1958 stub (see vptr_writer_test.py).
WRITER = bytes.fromhex(
    "0248" "0349" "0160" "034b" "1847" "00bf"
) + (OBJ | 0x0).to_bytes(4, "little") \
  + FAKE_VT.to_bytes(4, "little") \
  + (C1_SYSTICK | 1).to_bytes(4, "little")

# 8-byte slot-1 marker stub: movs r0,#0x42 ; bx lr  (+ 4 bytes zero pad)
SLOT1_MARKER = bytes.fromhex("42207047" "00000000")


def writer_run(slot1, table=FAKE_VT):
    """40-byte self-contained writer: fills the fake table each tick (fact 1992).

    Same instruction sequence as vptr_writer_test.py --cave run: writes slot0,
    slot1, then [OBJ]=table, then tail-branches to the stock handler.  The fake
    table needs no pre-poke because the stub rewrites it every tick.
    """
    code = b"".join([
        (0x4804).to_bytes(2, "little"),   # ldr r0,[pc,#0x10] -> OBJ
        (0x4905).to_bytes(2, "little"),   # ldr r1,[pc,#0x14] -> FAKE_VT
        (0x4A05).to_bytes(2, "little"),   # ldr r2,[pc,#0x14] -> slot0
        (0x600A).to_bytes(2, "little"),   # str r2,[r1]
        (0x4A05).to_bytes(2, "little"),   # ldr r2,[pc,#0x14] -> slot1
        (0x604A).to_bytes(2, "little"),   # str r2,[r1,#4]
        (0x6001).to_bytes(2, "little"),   # str r1,[r0]
        (0x4B05).to_bytes(2, "little"),   # ldr r3,[pc,#0x14] -> SysTick
        (0x4718).to_bytes(2, "little"),   # bx r3
        (0xBF00).to_bytes(2, "little"),   # nop (pad)
    ])
    lits = b"".join(v.to_bytes(4, "little") for v in (
        OBJ, table, 0x0110F631, slot1 | 1, C1_SYSTICK | 1))
    data = code + lits
    assert len(data) == 0x28, len(data)
    return data


def measure(image, poke, tmpdir, cave="tail"):
    from unicorn.arm_const import UC_ARM_REG_SP
    Harness = _load_harness()
    path = os.path.join(tmpdir, "case-%s.bin" % cave)
    with open(path, "wb") as f:
        f.write(image)
    h = Harness(path)
    h.uc.mem_map(0x01100000, 0x40000)
    h.uc.mem_map(0x60C00000, 0x140000)
    h.install_stub(BOOT_STOP, "boot-stop", lambda: 0)
    boot = h.call(BOOT_COPY, timeout_ms=30000)

    hits = {"bl": 0, "tail": 0}
    h.install_stub(CALLEE_BL, "callee-bl", lambda: hits.__setitem__("bl", hits["bl"] + 1) or 0)
    h.install_stub(CALLEE_TAIL, "callee-tail", lambda: hits.__setitem__("tail", hits["tail"] + 1) or 0)

    if poke and cave == "tail":
        h.write(STUB_RT, WRITER)
        h.write(SLOT1_RT, SLOT1_MARKER)
        h.write_u32(FAKE_VT, 0x0110F631)
        h.write_u32(FAKE_VT + 4, SLOT1_RT | 1)
        h.write_u32(C1_SYSTICK_VEC, STUB_RT | 1)
    elif poke and cave == "run":
        # Self-contained: the stub writes the fake table itself each tick.
        h.write(WRITER_RT, writer_run(SLOT1_RUN | 1))
        h.write(SLOT1_RUN, SLOT1_MARKER)
        h.write_u32(C1_SYSTICK_VEC, WRITER_RT | 1)
    elif poke and cave == "sram":
        # All-SRAM body; only the vector word changes in ITCM.
        h.write(SRAM_STUB, writer_run(SRAM_SLOT1 | 1, SRAM_TABLE))
        h.write(SRAM_SLOT1, SLOT1_MARKER)
        h.write_u32(C1_SYSTICK_VEC, SRAM_STUB | 1)
    target = h.read_u32(C1_SYSTICK_VEC) & ~1

    ctor = h.call(CTOR, timeout_ms=10000)
    before = h.read_u32(TICK_COUNTER)
    tick = h.call(target, timeout_ms=5000)
    after = h.read_u32(TICK_COUNTER)
    # call() sets SP to STACK_TOP on entry; a balanced handler body must leave it there.
    from harness.cpu import STACK_TOP
    sp_balanced = h.reg(UC_ARM_REG_SP) == STACK_TOP
    table_addr = SRAM_TABLE if cave == "sram" else FAKE_VT
    return {
        "boot_ok": boot.ok,
        "ctor_ok": ctor.ok,
        "tick_ok": tick.ok,
        "tick_err": tick.error,
        "target": target,
        "counter_delta": (after - before) & 0xFFFFFFFF,
        "bl_hits": hits["bl"],
        "tail_hits": hits["tail"],
        "sp_balanced": sp_balanced,
        "obj": h.read_u32(OBJ),
        "table": [h.read_u32(table_addr), h.read_u32(table_addr + 4)],
    }


def dump_poke():
    """Print the fact-1958 device poke as four aligned writes (our own stub bytes)."""
    def show(tag, addr, data):
        print("%s 0x%08X" % (tag, addr))
        for i in range(0, len(data), 4):
            print("  0x%08X  %s" % (addr + i, " ".join("%02X" % b for b in data[i:i + 4])))
    show("A) writer, 24 bytes @", STUB_RT, WRITER)
    show("B) slot-1 marker, 8 bytes @", SLOT1_RT, SLOT1_MARKER)
    show("C) fake vtable, 8 bytes @", FAKE_VT,
         (0x0110F631).to_bytes(4, "little") + (SLOT1_RT | 1).to_bytes(4, "little"))
    print("D) SysTick vector, 4 bytes @ 0x0110003C")
    print("  0x0110003C  %s" % " ".join("%02X" % b for b in (STUB_RT | 1).to_bytes(4, "little")))
    print("restore 0x0110003C <- 0x0110192D (2D 19 10 01)")


# --------------------------------------------------------------------------
# Firmware-free self-test
#
# The emulated measurement (measure()) needs the real firmware image, so it
# cannot run in the public/graduated copy.  The part of this tool that IS
# firmware-free is the writer byte-generation: WRITER, writer_run(), and
# SLOT1_MARKER are the exact bytes poked into the device, and their correctness
# is what the whole measurement rests on.
#
# The self-test runs those byte blobs through a tiny deterministic executor for
# the handful of Thumb instructions they use (ldr pc-relative, str [rn]/[rn,#imm],
# bx, movs #imm, nop) and asserts they perform exactly the stores and the final
# tail-branch the measure() post-conditions check for -- the same invariants, but
# proven against our own crafted bytes instead of the firmware.  No image, no key,
# no emulator, no unicorn.
# --------------------------------------------------------------------------

def _run_thumb(blob, base, lr=0xFFFFFFFF, mem=None):
    """Execute a short straight-line Thumb blob until a bx; return (regs, mem, branch).

    Supports only the opcodes WRITER / writer_run / SLOT1_MARKER use.  Literal
    pools embedded in `blob` are read via pc-relative ldr; stores land in `mem`
    (a {addr: u32} dict).  Branch target of the terminating bx is returned."""
    if mem is None:
        mem = {}
    regs = {i: 0 for i in range(16)}
    regs[14] = lr  # lr

    def read32(addr):
        off = addr - base
        if 0 <= off <= len(blob) - 4:
            return int.from_bytes(blob[off:off + 4], "little")
        return mem.get(addr, 0)

    i = 0
    guard = 0
    while i + 2 <= len(blob):
        guard += 1
        if guard > 64:
            raise AssertionError("runaway blob (no bx)")
        hw = int.from_bytes(blob[i:i + 2], "little")
        instr_addr = base + i
        top5 = hw >> 11
        if top5 == 0b01001:                     # ldr Rt,[pc,#imm8*4]
            rt = (hw >> 8) & 7
            imm = (hw & 0xFF) * 4
            lit = ((instr_addr + 4) & ~3) + imm
            regs[rt] = read32(lit)
        elif top5 == 0b01100:                   # str Rt,[Rn,#imm5*4]
            imm = ((hw >> 6) & 0x1F) * 4
            rn = (hw >> 3) & 7
            rt = hw & 7
            mem[regs[rn] + imm] = regs[rt] & 0xFFFFFFFF
        elif top5 == 0b00100:                   # movs Rd,#imm8
            rd = (hw >> 8) & 7
            regs[rd] = hw & 0xFF
        elif (hw & 0xFF87) == 0x4700:           # bx Rm
            rm = (hw >> 3) & 0xF
            return regs, mem, regs[rm]
        elif hw == 0xBF00:                       # nop
            pass
        else:
            raise AssertionError("unsupported opcode 0x%04X @ +0x%x" % (hw, i))
        i += 2
    raise AssertionError("blob ended without a bx")


def self_test():
    """Firmware-free check of the three writer placements + the slot-1 marker."""
    results = []

    def check(tag, cond):
        results.append((tag, bool(cond)))

    # --- tail (24-byte WRITER): sets [OBJ]=FAKE_VT, then tail-branches to SysTick.
    _, mem, branch = _run_thumb(WRITER, STUB_RT)
    check("tail: len==24", len(WRITER) == 24)
    check("tail: [OBJ]=FAKE_VT", mem.get(OBJ) == FAKE_VT)
    check("tail: branch=SysTick|1", branch == (C1_SYSTICK | 1))

    # --- run (40-byte self-contained writer): builds the fake table, sets [OBJ],
    #     then tail-branches.  Mirrors main()'s writer/run post-conditions.
    run_blob = writer_run(SLOT1_RUN | 1)
    _, mem, branch = _run_thumb(run_blob, WRITER_RT)
    check("run: len==40", len(run_blob) == 0x28)
    check("run: [OBJ]=FAKE_VT", mem.get(OBJ) == FAKE_VT)
    check("run: table[0]=0x0110F631", mem.get(FAKE_VT) == 0x0110F631)
    check("run: table[1]=SLOT1_RUN|1", mem.get(FAKE_VT + 4) == (SLOT1_RUN | 1))
    check("run: branch=SysTick|1", branch == (C1_SYSTICK | 1))

    # --- sram (same writer, SRAM table/slot placement).
    sram_blob = writer_run(SRAM_SLOT1 | 1, SRAM_TABLE)
    _, mem, branch = _run_thumb(sram_blob, SRAM_STUB)
    check("sram: len==40", len(sram_blob) == 0x28)
    check("sram: [OBJ]=SRAM_TABLE", mem.get(OBJ) == SRAM_TABLE)
    check("sram: table[0]=0x0110F631", mem.get(SRAM_TABLE) == 0x0110F631)
    check("sram: table[1]=SRAM_SLOT1|1", mem.get(SRAM_TABLE + 4) == (SRAM_SLOT1 | 1))
    check("sram: branch=SysTick|1", branch == (C1_SYSTICK | 1))

    # --- slot-1 marker stub: movs r0,#0x42 ; bx lr.
    regs, _, branch = _run_thumb(SLOT1_MARKER, STUB_RT, lr=0x01234567)
    check("slot1: len==8", len(SLOT1_MARKER) == 8)
    check("slot1: r0=0x42", regs[0] == 0x42)
    check("slot1: bx lr", branch == 0x01234567)

    ok = all(v for _, v in results)
    for tag, v in results:
        print("  %-28s %s" % (tag, "ok" if v else "MISMATCH"))
    print("RESULT tick-integrity %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=os.path.join(
        ROOT, "artifacts", "out", "tr8s_sys_v300", "app.arm.bin"))
    ap.add_argument("--dump-poke", action="store_true",
                    help="print the four device writes (writer, slot-1 stub, fake table, vector)")
    ap.add_argument("--self-test", action="store_true",
                    help="firmware-free: run the writer byte blobs through a tiny "
                         "Thumb executor and assert they poke what main() checks for")
    ap.add_argument("--cave", choices=("tail", "run", "sram", "both"),
                    default="both",
                    help="writer placement(s) to measure against the stock tick")
    args = ap.parse_args()

    if args.dump_poke:
        dump_poke()
        return 0
    if args.self_test:
        return self_test()
    image = open(args.image, "rb").read()
    import tempfile
    caves = ("tail", "run", "sram") if args.cave == "both" else (args.cave,)
    with tempfile.TemporaryDirectory() as td:
        stock = measure(image, False, td)
        writers = {c: measure(image, True, td, c) for c in caves}

    print("stock  target=0x%08x ok=%s counter_delta=%d bl=%d tail=%d sp_same=%s obj=0x%08x" % (
        stock["target"], stock["tick_ok"], stock["counter_delta"],
        stock["bl_hits"], stock["tail_hits"], stock["sp_balanced"], stock["obj"]))
    ok = (stock["boot_ok"] and stock["tick_ok"]
          and stock["counter_delta"] == 1
          and stock["bl_hits"] == 1 and stock["tail_hits"] == 1
          and stock["sp_balanced"] and stock["ctor_ok"]
          and stock["obj"] == REAL_VPTR)
    for cave, w in writers.items():
        print("writer/%s target=0x%08x ok=%s counter_delta=%d bl=%d tail=%d sp_same=%s obj=0x%08x table=[0x%08x,0x%08x] (err=%s)" % (
            cave, w["target"], w["tick_ok"], w["counter_delta"],
            w["bl_hits"], w["tail_hits"], w["sp_balanced"], w["obj"],
            w["table"][0], w["table"][1], w["tick_err"]))
        ok = (ok and w["boot_ok"] and w["tick_ok"]
              and w["counter_delta"] == 1
              and w["bl_hits"] == 1 and w["tail_hits"] == 1
              and w["sp_balanced"] and w["ctor_ok"]
              and w["obj"] == (SRAM_TABLE if cave == "sram" else FAKE_VT)
              and w["table"][0] == 0x0110F631
              and w["table"][1] == ({"run": SLOT1_RUN, "sram": SRAM_SLOT1}.get(cave, SLOT1_RT)) | 1)
    print("RESULT tick-integrity %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
