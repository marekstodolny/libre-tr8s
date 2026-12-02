"""Milestone 5: the firmware's own reader verifies m4's output."""
from __future__ import annotations

import os
import struct
import zlib

from . import OUT_DIR
from targets.container_read import read_back


def run(h, verbose=True):
    print("\n== milestone 5: the firmware's own reader verifies m4's output ==")
    here = OUT_DIR
    m4_path = os.path.join(here, "m4_capture.t8p")
    m3_path = os.path.join(here, "m3_capture.t8p")
    if not os.path.isfile(m4_path):
        print("   m4_capture.t8p missing -- run `emu.py m4` first")
        return False
    good = open(m4_path, "rb").read()

    def flip(data, off, mask=0xFF):
        out = bytearray(data)
        out[off] ^= mask
        return bytes(out)

    def resealed(data, off, fill):
        """Rewrite header bytes [off, off+len(fill)) and re-seal header+0x3C.

        This *constructs a test input* (the 0x3C value here is Python, not evidence); the
        question it answers is whether the reader interprets those header bytes at all.
        """
        out = bytearray(data)
        out[off:off + len(fill)] = fill
        struct.pack_into("<I", out, 0x3C, zlib.crc32(bytes(out[:0x3C])) & 0xFFFFFFFF)
        return bytes(out)

    cases = [
        ("m4_capture.t8p as produced", good, True,
         "accepted: magic, header+0x3C, entry self-CRCs, table CRC"),
        ("entry[0] +0x1C self-CRC flipped", flip(good, 0x40 + 0x1C), False,
         "0x6000D1F6 rejects the entry"),
        ("header 0x3C self-CRC flipped", flip(good, 0x3C), False,
         "0x6000D168 rejects the header"),
        ("header 0x20 flipped, 0x3C left stale", flip(good, 0x20), False,
         "0x20..0x2B sit inside the 0x3C range, so any edit breaks the header CRC"),
        ("header 0x20..0x2B rewritten, 0x3C resealed",
         resealed(good, 0x20, b"\xA5" * 12), True,
         "the reader never interprets those 12 bytes -- only 0x3C covers them"),
        ("PTN payload byte flipped", flip(good, 0x90 + 0x10), True,
         "entry+0x18 data CRC is not checked on this path"),
        ("truncated inside the PTN data", good[:0x120], False,
         "next entry's fread comes up short (then the C error path is reached)"),
        ("last byte dropped (WAVE payload)", good[:-1], True,
         "the WAVE data is seeked over, never read"),
    ]
    if os.path.isfile(m3_path):
        cases.append(("m3_capture.t8p (size-0 sections)",
                      open(m3_path, "rb").read(), False,
                      "0x6000C714 requires size != 0"))

    ok = True
    for label, payload, expect_accept, why in cases:
        res = read_back(h, payload)
        accepted = res.ok and res.ret == 0
        if accepted:
            verdict = "accepted"
        elif res.ok:
            verdict = f"rejected r0=0x{(res.ret or 0):08x}"
        else:
            verdict = "fault in the C error path"
        agree = accepted == expect_accept
        ok = ok and agree
        print(f"   {label:40} {verdict:24} {'ok' if agree else 'UNEXPECTED'}")
        print(f"      {why}")
        if not res.ok:
            print(f"      {res}")
    print("   reader checks (read from 0x6000C77E / 0x6000C714 / 0x6000C6D6):")
    print("      file name via the container object -> 4-byte magic compare")
    print("      header+0x3C == CRC32(header[0:0x3C]);  header+4 == 0;  header+8 != 0")
    print("      per entry: +0x1C self-CRC; size != 0; then fseek over the data")
    print("      header+0x38 == CRC32(entry array)  -- entry +0x18 (data CRC) is NOT checked")
    print(f"   RESULT: {'PASS' if ok else 'FAIL'}")
    return ok
