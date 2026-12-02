#!/usr/bin/env python3
"""selftest.py -- regression net for the emulator harness.

Runs every milestone as a subprocess with the project venv and asserts the things that must not
drift: the m1 copy count, m3's byte-exact output, m4's every-CRC-OK result, m5's acceptance
verdicts, m6's byte-for-byte round trip of real device records and m7's PTN record copy.  Stdlib
only; run it from anywhere:

    tools/emu/.venv/bin/python tools/emu/selftest.py          # or plain python3, it re-execs itself

Exit status 0 = all assertions hold.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys

import paths

HERE = os.path.dirname(os.path.abspath(__file__))
M3_SHA256 = "a5b1726ab0541efd56d104798f091ee2d753b11e402c0d1e9f4456a1a0f498c8"   # frozen
M4_SHA256 = "573e1fbba6a6131498c64c42fe23f27760171bf28a6b408583eb95593a7b3ec7"   # frozen
M6_SHA256 = "330339e8bc867b4e0953b665208b91cdba2235fb3a58ee5f6797cb13a394da4d"   # frozen
M6_MULTI_SHA256 = "71f92206eddeb62f8344e5abd8f9fc337e911224c7fd23957840864b9f6052f7"  # frozen


def python():
    for candidate in (os.path.join(HERE, ".venv", "bin", "python"), sys.executable):
        if os.path.isfile(candidate):
            return candidate
    return sys.executable


def run(mode, timeout=180, extra=()):
    proc = subprocess.run([python(), os.path.join(HERE, "emu.py"), mode, *extra],
                          cwd=HERE, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, proc.stdout + proc.stderr


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    failures = []

    def check(name, cond, detail=""):
        print(f"  {'ok  ' if cond else 'FAIL'}  {name}" + (f"   {detail}" if detail else ""))
        if not cond:
            failures.append(name)

    print("milestone runs:")
    for mode in ("m1", "m2", "m3", "m4", "m5", "m6", "m7", "m8"):
        rc, out = run(mode)
        check(f"{mode} exits 0", rc == 0, f"rc={rc}")
        if mode == "m1":
            check("m1 625/625", "625/625 copies verified" in out)
        if mode == "m3":
            check("m3 prints PASS", "RESULT: PASS" in out)
        if mode == "m4":
            check("m4 prints PASS", "RESULT: PASS" in out)
        if mode == "m5":
            check("m5 prints PASS", "RESULT: PASS" in out)
            check("m5 firmware reader accepts m4 file",
                  "m4_capture.t8p as produced" in out and "accepted" in out)
        if mode == "m6":
            check("m6 prints PASS", "RESULT: PASS" in out)
            # four records in phase A + the same four again in the multi-record container
            check("m6 every record round-trips (8 comparisons, 0 differing bytes)",
                  out.count("0 differing byte(s)  OK") == 8,
                  f"count={out.count('0 differing byte(s)  OK')}")
            check("m6 uses a real export",
                  "0r8s_ptn.t8p" in out and "count 97 stride 0x5fb8" in out)
        if mode == "m7":
            check("m7 prints PASS", "RESULT: PASS" in out)
            check("m7 loaders accept the emulator's own file",
                  out.count("job+0x118=1  accepted") == 3)
            check("m7 copies 4 PTN records into 0x6072a974",
                  out.count("== the file record") == 4)
            check("m7 rejects index == count", "rejected" in out and "0xffffef35" in out)
            # T23 round trip: the KIT section-step loader 0x600895C4 -> 0x6000FDBC loads the
            # KIT section out of the emulator's own file into 0x6040F9B4, byte-for-byte.
            check("m7 KIT section loads from the emulator's own file",
                  "== the container's KIT payload: True" in out)
        if mode == "m8":
            check("m8 prints PASS", "RESULT: PASS" in out)
            check("m8 driver reaches the pattern-store dispatch and stops at the null method",
                  "stops at the null method: True" in out)
            check("m8 blocker is the device dispatch, not 0x40105084",
                  "lr=0x0100f131" in out)

    print("frozen artifacts:")
    check("m3_capture.t8p sha256", sha(os.path.join(paths.OUT_DIR, "m3_capture.t8p")) == M3_SHA256)
    check("m4_capture.t8p sha256", sha(os.path.join(paths.OUT_DIR, "m4_capture.t8p")) == M4_SHA256)
    check("m6_capture.t8p sha256", sha(os.path.join(paths.OUT_DIR, "m6_capture.t8p")) == M6_SHA256)
    check("m6_capture_multi.t8p sha256",
          sha(os.path.join(paths.OUT_DIR, "m6_capture_multi.t8p")) == M6_MULTI_SHA256)

    print("container CRCs (t8pcheck):")
    for name in ("m4_capture.t8p", "m6_capture.t8p", "m6_capture_multi.t8p"):
        proc = subprocess.run([python(), os.path.join(HERE, "t8pcheck.py"),
                               os.path.join(paths.OUT_DIR, name)], capture_output=True, text=True)
        check(f"t8pcheck {name} exits 0", proc.returncode == 0, f"rc={proc.returncode}")

    print(f"\n{'PASS' if not failures else 'FAIL: ' + ', '.join(failures)}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
