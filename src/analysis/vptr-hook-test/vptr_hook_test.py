#!/usr/bin/env python3
"""vptr_hook_test.py -- prove the RX-sink vtable slot hook in the emulator (LOCAL).

The live edge (v3.00) is:

  sink object 0x20091AF8 --[vptr]--> 0x01137D0C (in the 0x01100000 staged image)
      slot0 = 0x0110F631  (per-packet accumulate + dispatch)
      slot1 = 0x0112E6B5  (SysEx choke)
  dispatch at 0x600E9CD8: ldr r6,[vptr,#4]; blx r6

The staged image is copied at boot by 0x60001D50: 0x3BCE8 bytes from file
0x600DA600 to 0x01100000.  This tool copies the *same* way, then drives the sink's
slot0 (0x600E9C30) with a USB-MIDI CIN stream that carries a genuine Roland RQ1
frame, and records whether control reaches 0x0112E6B4 (stock) or a stub.

Modes:
  vtable  patch the file word at 0x60112310 (runtime slot1 0x01137D10) to point at
          a stub placed in the copied staged image at runtime 0x01137D14.
  object  leave the vtable alone; after staging write [0x20091AF8] to a 2-entry
          SRAM fake vtable whose slot1 is the same stub (simulates a runtime writer).

Stub kinds:
  marker  movs r0,#0x42 ; bx lr          -> final call returns 0x42, choke not run
  pass    ldr r3,[pc,#0] ; bx r3 ; .word choke|1  -> transparent tail call

Usage:
  python3 vptr_hook_test.py [--mode {vtable,object}] [--stub {marker,pass}] [--image PATH]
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
VT_FILE = 0x60112310          # runtime 0x01137D10 (slot 1)
STUB_RT = 0x01137D14          # 8 bytes of zero vtable slots 2-3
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
STUB_BYTES = {
    "marker": bytes.fromhex("42207047"),                       # movs r0,#0x42 ; bx lr
    "pass": bytes.fromhex("004b1847") + struct.pack("<I", CHOKE_RT | 1),  # ldr/bx
}


def patched(image, mode, stub_kind):
    out = bytearray(image)
    off = STUB_RT - BLOB_DST + BLOB_SRC - IMG_BASE
    out[off:off + len(STUB_BYTES[stub_kind])] = STUB_BYTES[stub_kind]
    if mode == "vtable":
        out[VT_FILE - IMG_BASE:VT_FILE - IMG_BASE + 4] = struct.pack("<I", STUB_RT | 1)
    return out


def rq1_frame():
    """F0 41 10 00 00 00 45 11 <addr4> <checksum> F7 (Roland RQ1)."""
    addr = bytes([0x10, 0x00, 0x00, 0x00])
    chk = (0x80 - (sum(addr) & 0x7F)) & 0x7F
    return bytes.fromhex("f0411000000045") + bytes([0x11]) + addr + bytes([chk, 0xF7])


def cin_packets(frame):
    """[cable<<4 | CIN, b0, b1, b2] packets; final CIN 5/6/7 by remainder."""
    out = []
    n = len(frame)
    for i in range(0, n, 3):
        chunk = frame[i:i + 3]
        cin = 4 if i + 3 < n else {1: 5, 2: 6, 3: 7}[len(chunk)]
        b = list(chunk) + [0] * (3 - len(chunk))
        out.append(cin | (b[0] << 8) | (b[1] << 16) | (b[2] << 24))
    return out


def run_case(image, mode, stub_kind, tmpdir):
    pat = patched(image, mode, stub_kind)
    fd, path = tempfile.mkstemp(suffix=".bin", dir=tmpdir)
    os.close(fd)
    with open(path, "wb") as f:
        f.write(pat)
    h = Harness(path)
    # map the staged-image runtime window and the second boot copy destination
    h.uc.mem_map(BLOB_DST, 0x40000)
    h.uc.mem_map(0x60C00000, 0x140000)
    # let 0x60001D50 run both copy loops, then stop instead of the RTOS wait
    h.install_stub(BOOT_STOP, "boot-stop", lambda: 0)
    boot = h.call(BOOT_COPY, timeout_ms=30000)

    hits = {"stub": 0, "choke": 0}
    def code_hook(uc, address, size, ud):
        if (address & ~1) == STUB_RT:
            hits["stub"] += 1
        elif (address & ~1) == CHOKE_RT:
            hits["choke"] += 1
    h.uc.hook_add(UC_HOOK_CODE, code_hook, begin=STUB_RT, end=STUB_RT + 8)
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

    ctor = h.call(CTOR)
    if not ctor.ok:
        return {"error": f"ctor {ctor.error}"}
    if mode == "object":
        h.write_u32(FAKE_VT, 0x0110F631)
        h.write_u32(FAKE_VT + 4, STUB_RT | 1)
        h.write_u32(OBJ, FAKE_VT)

    frame = rq1_frame()
    results = [h.call(SLOT0, args=(OBJ, w), timeout_ms=10000) for w in cin_packets(frame)]
    last = results[-1]
    slot1 = h.read_u32(h.read_u32(OBJ) + 4)
    return {
        "boot_ok": boot.ok,
        "slot1": slot1,
        "stub_hits": hits["stub"],
        "choke_hits": hits["choke"],
        "dt": [(hex(a), n, b.hex()) for a, n, b in dt],
        "frame": frame.hex(),
        "last_ok": last.ok,
        "last_ret": last.ret,
        "last_err": last.error,
        "pass": True,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("vtable", "object"), default="vtable")
    ap.add_argument("--stub", choices=("marker", "pass"), default="pass")
    ap.add_argument("--image", default=os.path.join(ROOT, "artifacts", "out", "tr8s_sys_v300", "app.arm.bin"))
    args = ap.parse_args()

    image = open(args.image, "rb").read()
    print("image  %s  sha256 %s  size %d" % (args.image, hashlib.sha256(image).hexdigest(), len(image)))
    with tempfile.TemporaryDirectory() as td:
        stock = run_case(image, "stock", "marker", td)
        patched_run = run_case(image, args.mode, args.stub, td)

    print("frame  %s" % patched_run.get("frame"))
    print("stock   choke_hits=%s stub_hits=%s dt=%s last_ok=%s ret=%s" % (
        stock.get("choke_hits"), stock.get("stub_hits"), stock.get("dt"),
        stock.get("last_ok"), stock.get("last_ret")))
    print("patched mode=%s stub=%s slot1=0x%08x choke_hits=%s stub_hits=%s dt=%s last_ok=%s ret=%s" % (
        args.mode, args.stub, patched_run.get("slot1", 0), patched_run.get("choke_hits"),
        patched_run.get("stub_hits"), patched_run.get("dt"),
        patched_run.get("last_ok"), patched_run.get("last_ret")))

    ok = True
    if stock.get("choke_hits") != 1 or stock.get("stub_hits") != 0:
        ok = False
    if args.stub == "marker":
        ok = ok and patched_run.get("stub_hits") == 1 and patched_run.get("choke_hits") == 0
        ok = ok and patched_run.get("last_ok") and patched_run.get("last_ret") == 0x42
    else:
        ok = ok and patched_run.get("stub_hits") == 1 and patched_run.get("choke_hits") == 1
        ok = ok and patched_run.get("last_ok")
        ok = ok and stock.get("dt") == patched_run.get("dt")
    print("RESULT %s/%s %s" % (args.mode, args.stub, "PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
