"""Synthetic-data tests for preset_container.py (no Roland files needed)."""
import io
import os
import random
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import preset_container as ip  # noqa: E402


def section(tag: bytes, count: int, stride: int, fill: int) -> bytes:
    data = b"".join((b"name%02d" % k).ljust(16) + bytes([fill]) * (stride - 16) for k in range(count))
    hdr = bytearray(0x20)
    hdr[0:4] = tag
    struct.pack_into("<I", hdr, 0x08, len(data))
    struct.pack_into("<II", hdr, 0x10, count, stride)
    w1 = ip.crc32(data)
    hdr[0x18:0x1C] = struct.pack("<I", w1)
    hdr[0x1C:0x20] = struct.pack("<I", ip.crc32(bytes(hdr[:0x1C])))
    return bytes(hdr) + data


def make_tr8s() -> bytes:
    secs = [section(b"PTN ", 3, 48, 1), section(b"KIT ", 2, 32, 2), section(b"TONE", 4, 24, 3)]
    head = bytearray(0x40)
    head[0:4] = b"TR8S"
    struct.pack_into("<I", head, 0x08, len(secs))
    headers = b"".join(s[:0x20] for s in secs)
    struct.pack_into("<I", head, 0x38, ip.crc32(headers))
    struct.pack_into("<I", head, 0x3C, ip.crc32(bytes(head[:0x3C])))
    return bytes(head) + b"".join(secs)


def make_init(dec: bytes) -> bytes:
    comp = ip.lzss_compress(dec)
    cs = len(comp)
    head = bytearray(0x30)
    head[0:4] = b"INIT"
    total = 0x30 + 3 * cs + 7 + 0x30
    struct.pack_into("<I", head, 4, total)
    for k in range(3):
        struct.pack_into("<I", head, 8 + 4 * k, cs)
        struct.pack_into("<I", head, 0x14 + 4 * k, len(dec))
    body = bytes(head) + comp * 3 + b"\0" * 7
    trailer = bytearray(head)
    blob = body + bytes(trailer)
    trailer[-4:] = struct.pack("<I", ip.crc32(blob[:-4]))
    return body + bytes(trailer)


class LzssTests(unittest.TestCase):
    def test_roundtrip(self):
        rnd = random.Random(7)
        for c in (b"", b"A", b"AB" * 3000, bytes(rnd.randrange(8) for _ in range(20000)),
                  bytes(rnd.randrange(256) for _ in range(5000))):
            enc = ip.lzss_compress(c)
            dec, used = ip.lzss_decompress(enc, max_out=len(c) or None)
            self.assertEqual(dec, c)
            self.assertEqual(used, len(enc))

    def test_back_reference_wraps_ring(self):
        data = bytes(range(256)) * 40
        dec, _ = ip.lzss_decompress(ip.lzss_compress(data), max_out=len(data))
        self.assertEqual(dec, data)


class ContainerTests(unittest.TestCase):
    def setUp(self):
        self.dec = make_tr8s()
        self.data = make_init(self.dec)

    def test_header_and_decode(self):
        h = ip.parse_header(self.data)
        self.assertEqual(h["uncomp_size"], [len(self.dec)] * 3)
        for which in range(3):
            out, _, _ = ip.decode_stream(self.data, which)
            self.assertEqual(out, self.dec)

    def test_sections_and_names(self):
        secs = ip.walk_sections(self.dec)
        self.assertEqual([s["tag"] for s in secs], ["PTN ", "KIT ", "TONE"])
        self.assertTrue(all(s["consistent"] for s in secs))
        self.assertEqual(ip.names_in(self.dec, secs[0])[:2], ["name00", "name01"])

    def test_verify_clean(self):
        rows = ip.verify(self.data)
        self.assertTrue(all(ok for _, ok, _ in rows), rows)

    def test_verify_detects_corrupt_trailer(self):
        bad = bytearray(self.data)
        bad[-1] ^= 0xFF
        rows = {n: ok for n, ok, _ in ip.verify(bytes(bad))}
        self.assertFalse(rows["INIT trailer file CRC"])

    def test_verify_detects_changed_section(self):
        dec = bytearray(self.dec)
        dec[0x40 + 0x20 + 20] ^= 1                      # flip a data byte in the first section
        rows = {n: ok for n, ok, _ in ip.verify(make_init(bytes(dec)))}
        self.assertFalse(rows["section PTN  checksum"])

    def test_bad_magic(self):
        with self.assertRaises(ValueError):
            ip.parse_header(b"NOPE" + b"\0" * 60)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.bin")
            with open(path, "wb") as f:
                f.write(self.data)
            for cmd, code in (("header", 0), ("sections", 0), ("strings", 0), ("verify", 0)):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(ip.main([cmd, path]), code, cmd)
            out = os.path.join(d, "o.bin")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(ip.main(["decode", path, "-o", out]), 0)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), self.dec)
            with redirect_stderr(io.StringIO()):
                self.assertEqual(ip.main(["header", os.path.join(d, "missing")]), 2)


if __name__ == "__main__":
    unittest.main()
