#!/usr/bin/env python3
"""emu.py -- CLI for the TR-8S function-level emulation harness.

The package behind it (harness/ + targets/ + milestones/) runs single functions of the application
image under Unicorn; see README.md.  This file only parses arguments and dispatches milestones.

Usage:
    python3 emu.py m1        # milestone 1: memcpy in TCM, verified
    python3 emu.py m2        # milestone 2: .t8p writer 0x6000FA76, file API stubbed
    python3 emu.py m3        # milestone 3: the .t8p container writer emits a real header
    python3 emu.py m4        # milestone 4: firmware CRC helpers -> every CRC field valid
    python3 emu.py m5        # milestone 5: the firmware's own reader accepts m4's file
    python3 emu.py m6        # milestone 6: a real device record round-trips byte for byte
    python3 emu.py m7        # milestone 7: the per-family section loaders (attempt)
    python3 emu.py m8        # milestone 8: run the firmware's own writer driver 0x60011CD6
    python3 emu.py all       # every milestone (default)
"""
from __future__ import annotations

import argparse
import os
import sys

import paths

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Harness          # noqa: E402
from milestones import (m1_copy, m2_section, m3_stream, m4_crc, m5_reader,     # noqa: E402
                        m6_records, m7_loaders, m8_driver)


def main(argv=None):
    ap = argparse.ArgumentParser(description="TR-8S function-level emulation harness")
    ap.add_argument("mode", nargs="?", default="all",
                    choices=["m1", "m2", "m3", "m4", "m5", "m6", "m7", "m8", "all"])
    ap.add_argument("--export", default=None,
                    help="device export to take the m6 record from (default: the live 0r8s export)")
    ap.add_argument("--records", default=None,
                    help="comma-separated PTN record indices for m6 (default: 0,1,48,96)")
    ap.add_argument("--image", default=paths.IMAGE)
    ap.add_argument("--trap", action="store_true",
                    help="enable the write trap over the trace region (perturbs IT-block code, see report)")
    ap.add_argument("--tcm", default=None,
                    help="pre-extracted TCM image; derived from the image if omitted")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.image):
        raise SystemExit(f"FATAL: image not found: {args.image}")
    h = Harness(args.image, args.tcm, trap=args.trap)
    ok = True
    if args.mode in ("m1", "all"):
        ok = m1_copy.run(h) and ok
    if args.mode in ("m2", "all"):
        m2_section.run(h)
    if args.mode in ("m3", "all"):
        ok = m3_stream.run(h) and ok
    if args.mode in ("m4", "all"):
        ok = m4_crc.run(h) and ok
    if args.mode in ("m5", "all"):
        ok = m5_reader.run(h) and ok
    if args.mode in ("m6", "all"):
        records = None
        if args.records:
            records = tuple(int(p, 0) for p in args.records.split(",") if p.strip())
        ok = m6_records.run(h, args.export, records or m6_records.M6_RECORDS) and ok
    if args.mode in ("m7", "all"):
        ok = m7_loaders.run(h) and ok
    if args.mode in ("m8", "all"):
        ok = m8_driver.run(h) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
