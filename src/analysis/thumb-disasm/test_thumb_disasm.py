import os
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bin2elf  # noqa: E402
import thumb_disasm as td  # noqa: E402

# Known Thumb-2 halfword encodings, little-endian as stored in the image:
#   bx lr      = 0x4770  -> 70 47
#   nop        = 0xbf00  -> 00 bf
#   movs r0,#0 = 0x2000  -> 00 20
KNOWN = bytes.fromhex("704700bf0020")


class Bin2ElfTest(unittest.TestCase):
    def test_header_fields(self):
        elf = bin2elf.build(b"\x70\x47", 0x60000000)
        self.assertEqual(elf[:4], b"\x7fELF")
        self.assertEqual(struct.unpack_from("<H", elf, 18)[0], bin2elf.EM_ARM)  # e_machine
        self.assertEqual(struct.unpack_from("<I", elf, 24)[0], 0x60000000)      # e_entry
        self.assertEqual(elf[-2:], b"\x70\x47")                                 # payload appended

    def test_deterministic(self):
        self.assertEqual(bin2elf.build(KNOWN, 0x1000), bin2elf.build(KNOWN, 0x1000))


class DisassembleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.img = os.path.join(self.tmp.name, "img.bin")
        with open(self.img, "wb") as f:
            f.write(KNOWN)

    def test_no_disassembler_returns_3(self):
        orig = td.find_disassembler
        td.find_disassembler = staticmethod(lambda: None)
        try:
            self.assertEqual(td.main([self.img, "1000"]), 3)
        finally:
            td.find_disassembler = orig

    def test_find_skips_objdump_without_arm(self):
        # A bare GNU objdump that exists but lacks ARM target support must NOT be chosen: the
        # skip guard and disassemble() both call find_disassembler, so returning an incapable
        # tool makes the guard run a test that then fails in disassemble() (rc != 0). On a
        # stock x86-only objdump (no "LLVM" in --version, no "arm" in --info) it returns None.
        orig_which, orig_run = td.shutil.which, td.subprocess.run

        def fake_which(name):
            return "/usr/bin/objdump" if name == "objdump" else None

        def fake_run(argv, *a, **k):
            return subprocess.CompletedProcess(
                argv, 0, stdout="GNU objdump (GNU Binutils)\ni386\n", stderr="")

        td.shutil.which, td.subprocess.run = fake_which, fake_run
        try:
            self.assertIsNone(td.find_disassembler())
        finally:
            td.shutil.which, td.subprocess.run = orig_which, orig_run

    @unittest.skipIf(td.find_disassembler() is None, "no disassembler installed")
    def test_known_thumb_decodes_and_is_stable(self):
        out1, rc = td.disassemble(self.img, 0x1000)
        out2, _ = td.disassemble(self.img, 0x1000)
        self.assertEqual(rc, 0)
        self.assertIn("bx", out1)                 # Thumb decode, not ARM garbage
        self.assertEqual(out1, out2)              # normalised: path-independent, stable
        self.assertNotIn(self.tmp.name, out1)     # temp path did not leak into output


if __name__ == "__main__":
    unittest.main()
