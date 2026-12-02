"""Synthetic-data tests for update_container.py (no Roland files needed)."""
import io
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import update_container as fw  # noqa: E402


def tar_member(name: bytes, data: bytes) -> bytes:
    h = bytearray(512)
    h[: len(name)] = name
    h[100:108] = b"0000644\0"
    h[124:136] = b"%011o\0" % len(data)
    h[148:156] = b"        "
    h[156] = ord("0")
    h[148:156] = b"%06o\0 " % fw.tar_checksum(bytes(h))
    return bytes(h) + data + b"\0" * (-len(data) % 512)


def fake_app1(payload: bytes) -> bytes:
    head = bytearray(fw.APP1_HDR)
    head[:9] = fw.APP1_MAGIC
    struct.pack_into("<I", head, 0x44, len(payload))
    return bytes(head) + payload + b"\0" * fw.APP1_TRAILER


def fake_container(app1_payload=b"\x11" * 64, init=b"INIT\x01\0\0\0" + b"\x22" * 40) -> bytes:
    out = tar_member(b"./_tmp/app.bin", fake_app1(app1_payload))
    out += tar_member(b"./_tmp/init.bin", init)
    out += b"\0" * 1024
    return out + b"\0" * (-len(out) % fw.TAR_BLOCKING)


def run(*argv):
    with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
        rc = fw.main(list(argv))
    return rc, out.getvalue()


class ContainerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.up = os.path.join(self.td.name, "UP.bin")
        with open(self.up, "wb") as f:
            f.write(fake_container())

    def test_members_classified(self):
        raw = open(self.up, "rb").read()
        kinds = [fw._classify(m["data"]) for m in fw.tar_members(raw)]
        self.assertEqual(kinds, ["app1", "init"])

    def test_verify_roundtrip_is_byte_identical(self):
        rc, _ = run("verify", self.up)
        self.assertEqual(rc, 0)

    def test_unpack_repack_identical(self):
        d = os.path.join(self.td.name, "work")
        out = os.path.join(self.td.name, "out", "UP.bin")
        self.assertEqual(run("unpack", self.up, d)[0], 0)
        self.assertEqual(run("repack", d, out)[0], 0)
        self.assertEqual(open(out, "rb").read(), open(self.up, "rb").read())

    def test_resized_member_gives_valid_container(self):
        d = os.path.join(self.td.name, "work")
        out = os.path.join(self.td.name, "out", "UP.bin")
        run("unpack", self.up, d)
        with open(os.path.join(d, "init.bin"), "wb") as f:
            f.write(b"INIT\x01\0\0\0" + b"\x33" * 700)
        run("repack", d, out)
        raw = open(out, "rb").read()
        self.assertEqual(len(raw) % fw.TAR_BLOCKING, 0)
        members = fw.tar_members(raw)  # raises on a bad header checksum
        self.assertEqual(len(members[1]["data"]), 8 + 700)

    def test_bad_tar_checksum_rejected(self):
        raw = bytearray(open(self.up, "rb").read())
        raw[0] ^= 0xFF
        with self.assertRaises(ValueError):
            fw.tar_members(bytes(raw))

    def test_info_runs(self):
        rc, out = run("info", self.up)
        self.assertEqual(rc, 0)
        self.assertIn("2 members", out)


if __name__ == "__main__":
    unittest.main()
