#!/usr/bin/env python3
"""emu_check.py -- emulate-first safety check for the monitor, on the PATCHED image.

    emu_check.py <patched_image> [profile]

Enters the cave with a PING and a SDRAM PEEK, stubs the stock host-path calls to
capture the reply, and asserts: PING carries the build marker 0x0320, and PEEK
returns a well-formed reply. No firmware is shipped and no ASM oracle is used -- it
runs on the user's own patched image at build time. Prints PASS last on success.
"""
import os
import sys

EMU = os.environ.get("TR8S_EMU")
if EMU:
    sys.path.insert(0, os.path.abspath(EMU))
from harness import Harness                                   # noqa: E402
from unicorn import UC_PROT_ALL                               # noqa: E402
from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2    # noqa: E402

CAVE = 0x60252F64
OBJ, DEV = 0x6024E58C, 0x10
FRAME_AT = 0x60B00000
MSGBLK_I, CTORA, RECORD_I, DISPATCH, REC_REL, MSG_REL = (
    0x60079906, 0x60079a14, 0x60079a1e, 0x60003970, 0x6007994c, 0x60079924)
VENEER = 0x60079b72
EXTRA_MAPS = [(0x40000000, 0x60000), (0x20000000, 0xC0000)]


def seed_byte(a):
    return (a ^ (a >> 8) ^ (a >> 16) ^ (a >> 24)) & 0xFF


def nib(buf):
    out = []
    for b in buf:
        out += [b >> 4, b & 0xF]
    return out


def frame(subcmd, payload):
    return bytes([0xF0, 0x41, 0x10, 0, 0, 0, 0x45, 0x12, 0x7D, subcmd, 0, 0]
                 + payload + [0x00, 0xF7])


def run_case(image, fr, seeds=()):
    h = Harness(image)
    for base, size in EXTRA_MAPS:
        try:
            h.uc.mem_map(base, size, UC_PROT_ALL)
        except Exception:
            pass
    for base, size in seeds:
        h.write(base, bytes(seed_byte(base + i) for i in range(size)))
    h.write(FRAME_AT, fr)
    state = {"reply": None}

    def cap():
        buf, ln = h.reg(UC_ARM_REG_R1), h.reg(UC_ARM_REG_R2)
        state["reply"] = bytes(h.read(buf, ln)) if 0 < ln <= 400 else b""
        return 0
    for a in (MSGBLK_I, RECORD_I, DISPATCH, REC_REL, MSG_REL, VENEER):
        h.install_stub(a, "s%x" % a, lambda: 0)
    h.install_stub(CTORA, "ctorA", cap)
    r = h.call(CAVE, args=(OBJ, DEV, FRAME_AT, len(fr)), timeout_ms=20000)
    if not r.ok:
        raise SystemExit(f"emu: cave call failed: {r.error}")
    return state["reply"]


def main(argv):
    if len(argv) < 2:
        print("usage: emu_check.py <patched_image> [profile]")
        return 2
    image = argv[1]
    ping = run_case(image, frame(0x00, []))
    if ping != bytes([0xF0, 0x7D, 0x00, 0x03, 0x02, 0x00, 0xF7]):
        print(f"FAIL ping marker: {ping.hex() if ping else None}")
        return 1
    peek = run_case(image, frame(0x01, nib((0x60000000).to_bytes(4, "big"))
                                 + nib((8).to_bytes(2, "big"))),
                    [(0x60000000, 16)])
    if not (peek and peek[0] == 0xF0 and peek[1] == 0x7D and peek[2] == 0x01
            and peek[-1] == 0xF7):
        print(f"FAIL peek reply: {peek.hex() if peek else None}")
        return 1
    print("emulate: ping marker 0x0320 ok; peek well-formed")
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
