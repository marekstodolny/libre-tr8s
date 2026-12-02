import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import roland_sysex as rs  # noqa: E402


class SysexTests(unittest.TestCase):
    def test_checksum_matches_published_roland_example(self):
        # The widely published "GS reset": F0 41 10 42 12 40 00 7F 00 41 F7
        self.assertEqual(rs.checksum(bytes((0x40, 0x00, 0x7F, 0x00))), 0x41)

    def test_wrap_matches_published_example(self):
        frame = rs.wrap(bytes((0x41, 0x10, 0x42, 0x12)), bytes((0x40, 0x00, 0x7F, 0x00)))
        self.assertEqual(rs.format_hex(frame), "F0 41 10 42 12 40 00 7F 00 41 F7")

    def test_unwrap_roundtrip(self):
        prefix = bytes((0x41, 0x10, 0x01, 0x02))
        body = bytes(range(0, 100, 7))
        self.assertEqual(rs.unwrap(rs.wrap(prefix, body), prefix), body)

    def test_bad_checksum_rejected(self):
        prefix = bytes((0x41, 0x10, 0x01))
        frame = bytearray(rs.wrap(prefix, b"\x01\x02"))
        frame[-2] ^= 0x01
        with self.assertRaises(rs.ChecksumError):
            rs.unwrap(bytes(frame), prefix)

    def test_wrong_prefix_and_framing_rejected(self):
        frame = rs.wrap(b"\x41\x10", b"\x01")
        with self.assertRaises(rs.FrameError):
            rs.unwrap(frame, b"\x41\x11")
        with self.assertRaises(rs.FrameError):
            rs.unwrap(frame[:-1], b"\x41\x10")

    def test_rejects_non_7bit(self):
        with self.assertRaises(ValueError):
            rs.wrap(b"\x41", b"\x80")

    def test_prefix_requires_model_id(self):
        with self.assertRaises(TypeError):
            rs.Prefix()  # no default model id, by design
        self.assertEqual(rs.Prefix(model_id=b"\x01\x02").bytes(b"\x12"), bytes((0x41, 0x10, 1, 2, 0x12)))

    def test_septets(self):
        self.assertEqual(rs.pack_septets(0x1234, 3), bytes((0x00, 0x24, 0x34)))
        self.assertEqual(rs.unpack_septets(rs.pack_septets(0x0FFFFFFF, 4)), 0x0FFFFFFF)
        with self.assertRaises(ValueError):
            rs.pack_septets(1 << 28, 4)

    def test_nibbles(self):
        data = bytes((0x00, 0xAB, 0xFF))
        self.assertEqual(rs.decode_nibbles(rs.encode_nibbles(data)), data)
        with self.assertRaises(rs.SysexError):
            rs.decode_nibbles(b"\x01")
        with self.assertRaises(rs.SysexError):
            rs.decode_nibbles(b"\x10\x01")


if __name__ == "__main__":
    unittest.main()
