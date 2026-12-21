#!/usr/bin/env python3
"""Self-contained tests for the keyless (control-word-0) packer. No key, no
firmware: a synthetic App1 member is re-packed as plaintext and checked with the
public container parser."""
import os
import struct
import sys
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import keyless_pack as kp  # noqa: E402

uc = kp.uc  # the public update_container module


def synth_app1(payload_len, ctrl=1):
    """A minimal valid App1_Main member: 0x60 header + payload + 0x40 trailer."""
    hdr = bytearray(0x60)
    hdr[:9] = b"App1_Main"
    struct.pack_into("<I", hdr, 0x44, payload_len)
    struct.pack_into("<I", hdr, 0x50, 0xAAAAAAAA)   # some stale check
    struct.pack_into("<I", hdr, 0x54, ctrl)         # encrypted marker (keyless must clear)
    payload = bytes(payload_len)
    trailer = bytearray(0x40)                        # 12 zeros + crc + text region
    return bytes(hdr) + payload + bytes(trailer)


class KeylessPack(unittest.TestCase):
    def test_member_is_plaintext_with_new_payload(self):
        template = synth_app1(payload_len=8, ctrl=1)
        plain = bytes(range(16))                      # length 16 != template's 8, %8 == 0
        member = kp.build_keyless_member(plain, template)
        info = uc.parse_app1(member)
        self.assertEqual(info["crypto_ctrl"], 0x00000000)   # control word 0 = plaintext
        self.assertEqual(info["payload_size"], len(plain))
        self.assertEqual(info["check_50"], zlib.crc32(plain) & 0xFFFFFFFF)
        # the payload bytes are our plaintext verbatim
        self.assertEqual(member[0x60:0x60 + len(plain)], plain)

    def test_odd_length_rejected(self):
        with self.assertRaises(ValueError):
            kp.build_keyless_member(b"\x00" * 7, synth_app1(8))


if __name__ == "__main__":
    unittest.main()
