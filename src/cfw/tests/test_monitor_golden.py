#!/usr/bin/env python3
"""Self-contained golden test for the monitor body.

Loads ONLY our compiled `golden/monitor_body.bin` into a synthetic all-zero image
(no firmware, no key, no oracle), enters the cave with each SysEx command, stubs
the stock host-path calls to capture the reply, and asserts it byte-for-byte
against locked golden constants. The constants were captured once from this body
and cross-checked against the hardware-proven build (provenance lives in the local
emu_check); here they are fixed.

Also, when arm-none-eabi-gcc is present, recompiles monitor.c and asserts the
rebuilt body reproduces golden/monitor_body.bin.
"""
import base64
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# the golden body is OUR compiled code, stored as base64 text (auditable, and the
# publishing guard forbids committing raw .bin files).
GOLDEN = os.path.join(HERE, "golden", "monitor_body.b64")
# first `arm-none-eabi-gcc --version` line the golden was built with; byte
# reproduction is only asserted under this exact toolchain (codegen is
# compiler-version specific), so CI's distro gcc still compiles but skips it.
GOLDEN_TOOLCHAIN = os.path.join(HERE, "golden", "monitor_body.toolchain")


def _emu_root(d):
    while d != "/" and not os.path.isdir(os.path.join(d, "src", "emulator", "unicorn-py")):
        d = os.path.dirname(d)
    return d


ROOT = _emu_root(HERE)
sys.path.insert(0, os.path.join(ROOT, "src", "emulator", "unicorn-py"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
os.environ.setdefault("TR8S_EMU", os.path.join(ROOT, "src", "emulator", "unicorn-py"))

try:
    import unicorn  # noqa: F401
    from harness import Harness  # noqa: F401
    HAVE_EMU = True
except Exception:
    HAVE_EMU = False

BASE = 0x60000000
IMAGE_SIZE = 0x26AFC0          # the v3.00 App1 image size (synthetic = all zero + our body)
CAVE = 0x60252F64
OBJ, DEV = 0x6024E58C, 0x10
FRAME_AT = 0x60B00000
DMA_BOUNCE = 0x60B80000

# the six host-path calls (reply route) + the chain veneer
MSGBLK_I, CTORA, RECORD_I, DISPATCH, REC_REL, MSG_REL = (
    0x60079906, 0x60079a14, 0x60079a1e, 0x60003970, 0x6007994c, 0x60079924)
VENEER = 0x60079b72

EXTRA_MAPS = [
    (0x40000000, 0x00060000),   # MMIO
    (0x20000000, 0x000C0000),   # SRAM
    (0x41000000, 0x01000000),   # DSP aperture
    (0x01100000, 0x00040000),   # CORE1 image window
    (0x01200000, 0x00100000),   # boot-ROM window (DMA source)
]


def seed_byte(a):
    return (a ^ (a >> 8) ^ (a >> 16) ^ (a >> 24)) & 0xFF


def _nib(buf):
    out = []
    for b in buf:
        out += [b >> 4, b & 0xF]
    return out


def frame(subcmd, payload_nibbles):
    body = [0xF0, 0x41, 0x10, 0x00, 0x00, 0x00, 0x45, 0x12, 0x7D, subcmd, 0x00, 0x00]
    body += payload_nibbles
    body += [0x00, 0xF7]
    return bytes(body)


def ping_frame():
    return frame(0x00, [])


def peek_frame(addr, n):
    return frame(0x01, _nib(addr.to_bytes(4, "big")) + _nib(n.to_bytes(2, "big")))


def poke_frame(addr, data):
    return frame(0x02, _nib(addr.to_bytes(4, "big")) + _nib(bytes(data)))


def dma_frame(src):
    return frame(0x04, _nib(src.to_bytes(4, "big")))


# golden replies: (kind, hex-or-None). Captured from golden/monitor_body.bin and
# cross-checked against the hardware-proven build.
CASES = {
    "ping":        (ping_frame(),                              (), ("reply", "f07d00030200f7")),
    "peek_sdram":  (peek_frame(0x60000000, 8), [(0x60000000, 16)], ("reply", "f07d0106000601060206030604060506060607f7")),
    "peek_mmio":   (peek_frame(0x40026200, 8), [(0x40026200, 16)], ("reply", "f07d0102000201020202030204020502060207f7")),
    "peek_tcm":    (peek_frame(0x01000000, 8), [(0x01000000, 16)], ("reply", "f07d0100010000000300020005000400070006f7")),
    "peek_sram":   (peek_frame(0x20000000, 8), [(0x20000000, 16)], ("reply", "f07d0102000201020202030204020502060207f7")),
    "peek_dsp":    (peek_frame(0x41480000, 8), [(0x41480000, 16)], ("reply", "f07d0100090008000b000a000d000c000f000ef7")),
    "peek_core1":  (peek_frame(0x01100000, 8), [(0x01100000, 16)], ("reply", "f07d0101010100010301020105010401070106f7")),
    "peek_nak":    (peek_frame(0x70000000, 8),                 (), ("reply", "f07d7ef7")),
    "poke_sdram":  (poke_frame(0x60B20000, [0xDE, 0xAD, 0xBE, 0xEF]), [(0x60B20000, 16)], ("reply", "f07d0200000004f7")),
    "poke_nak":    (poke_frame(0x01000000, [0x01]),            (), ("reply", "f07d7ef7")),
    "dma_bootrom": (dma_frame(0x01200000),      [(0x01200000, 64)], ("reply", "f07d0400010201020002030202020502040207020602090208020b020a020d020c020f020e0301030003030302030503040307030603090308030b030a030d030c030f030e0001000000030002000500040007000600090008000b000a000d000c000f000e0101010001030102010501040107010601090108010b010a010d010c010f010ef7")),
    "dma_nak":     (dma_frame(0x60000000),                     (), ("reply", "f07d7ef7")),
}


class MonitorGolden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(GOLDEN) as f:
            cls.body = base64.b64decode(f.read())
        img = bytearray(IMAGE_SIZE)
        img[CAVE - BASE:CAVE - BASE + len(cls.body)] = cls.body
        cls.synth = os.path.join(tempfile.mkdtemp(), "synth.bin")
        open(cls.synth, "wb").write(img)

    def _run_case(self, fr, seeds):
        from harness import Harness
        from unicorn import UC_HOOK_MEM_WRITE, UC_PROT_ALL
        from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2
        h = Harness(self.synth)
        for base, size in EXTRA_MAPS:
            try:
                h.uc.mem_map(base, size, UC_PROT_ALL)
            except Exception:
                pass
        for base, size in seeds:
            h.write(base, bytes(seed_byte(base + i) for i in range(size)))
        h.write(FRAME_AT, fr)
        state = {"reply": None, "chain": False}

        def cap_ctorA():
            buf, ln = h.reg(UC_ARM_REG_R1), h.reg(UC_ARM_REG_R2)
            state["reply"] = bytes(h.read(buf, ln)) if 0 < ln <= 400 else b""
            return 0
        for a in (MSGBLK_I, RECORD_I, DISPATCH, REC_REL, MSG_REL):
            h.install_stub(a, "s%x" % a, lambda: 0)
        h.install_stub(CTORA, "ctorA", cap_ctorA)

        def chained():
            state["chain"] = True
            return 0
        h.install_stub(VENEER, "veneer", chained)

        def on_write(uc, access, addr, size, value, user):
            if addr == 0x40001020:
                src = int.from_bytes(uc.mem_read(0x40001028, 4), "little")
                dst = int.from_bytes(uc.mem_read(0x4000102C, 4), "little")
                uc.mem_write(dst, bytes(seed_byte(src + i) for i in range(64)))
                cfg = int.from_bytes(uc.mem_read(0x40001024, 4), "little")
                uc.mem_write(0x40001024, ((cfg & ~0x70000) | (5 << 16)).to_bytes(4, "little"))
        h.uc.hook_add(UC_HOOK_MEM_WRITE, on_write, begin=0x40001000, end=0x40001040)

        r = h.call(CAVE, args=(OBJ, DEV, FRAME_AT, len(fr)), timeout_ms=20000)
        if not r.ok:
            self.fail(f"cave call failed: {r.error}")
        if state["chain"]:
            return ("chain",)
        rep = state["reply"]
        return ("reply", rep.hex() if rep is not None else None)

    @unittest.skipUnless(HAVE_EMU, "unicorn/harness not available (needs the emulator venv)")
    def test_golden_replies(self):
        for name, (fr, seeds, expect) in CASES.items():
            with self.subTest(case=name):
                self.assertEqual(self._run_case(fr, seeds), expect)

    def test_no_firmware_or_oracle_dependency(self):
        # the local oracle / crypto modules must never be pulled in, and the only
        # binary this test reads is our committed body under tests/golden.
        for mod in ("emu_check", "app1_crypto"):
            self.assertNotIn(mod, sys.modules, f"must not import {mod!r}")
        self.assertTrue(os.path.abspath(GOLDEN).startswith(os.path.abspath(HERE)),
                        "golden body must live under the test tree")
        self.assertEqual(os.path.basename(GOLDEN), "monitor_body.b64")

    @staticmethod
    def _golden_toolchain():
        try:
            return open(GOLDEN_TOOLCHAIN).read().strip()
        except OSError:
            return None

    def test_source_reproduces_body(self):
        gcc = shutil.which("arm-none-eabi-gcc")
        if not gcc:
            self.skipTest("arm-none-eabi-gcc not present")
        from build_body import build_body
        c = os.path.join(HERE, "..", "features", "monitor", "src", "monitor.c")
        tgt = os.path.join(HERE, "..", "targets", "tr8s-v3.00")
        with tempfile.TemporaryDirectory() as td:
            # always compile -- this catches any build breakage in monitor.c
            r = build_body([c], CAVE, tgt, td)
            rebuilt = open(r["bin_path"], "rb").read()
        # exact-byte reproduction is toolchain-specific; only assert it under the
        # compiler the golden was captured with. Other toolchains (e.g. CI's
        # distro gcc) still require a clean compile above but skip the compare.
        want = self._golden_toolchain()
        have = subprocess.run([gcc, "--version"], capture_output=True,
                              text=True).stdout.splitlines()[0].strip()
        if want and have != want:
            self.skipTest(f"golden built with {want!r}; have {have!r} -- "
                          "byte reproduction is toolchain-specific")
        self.assertEqual(rebuilt, self.body, "recompiled monitor.c != golden body")


if __name__ == "__main__":
    unittest.main()
