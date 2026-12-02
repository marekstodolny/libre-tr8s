"""Milestone 1: memcpy at 0x01006C56 through the TCM mapping."""
from __future__ import annotations

import hashlib

from harness.memory import TRACE_BASE

from fwprofile import module_profile as _profile
_P = _profile("milestones.m1_copy")
COPY_SRC = _P["COPY_SRC"]

MEMCPY_TCM = _P["MEMCPY_TCM"]
MEMCPY_TRAMP = _P["MEMCPY_TRAMP"]


def run(h, verbose=True):
    print("== milestone 1: memcpy at 0x01006C56 through the TCM mapping ==")
    print(f"   TCM image {len(h.tcm)} bytes, sha256 {hashlib.sha256(h.tcm).hexdigest()[:16]}…")
    src = COPY_SRC
    dst = TRACE_BASE
    payload = bytes((i * 7 + 13) & 0xFF for i in range(0x2000))
    h.write(src, payload)
    cases = [(0, 0, 1), (0, 0, 3), (0, 0, 4), (0, 0, 7), (0, 0, 16), (0, 0, 255),
             (1, 3, 64), (3, 1, 255), (5, 7, 1000), (0x100, 0x200, 0x800)]
    failures = 0
    traps_before = len(h.write_traps)
    for path_name, entry in (("0x01006C56", MEMCPY_TCM), ("0x60079866", MEMCPY_TRAMP)):
        for s_off, d_off, n in cases:
            h.write(dst, b"\xAA" * (d_off + n))
            res = h.call(entry, (dst + d_off, src + s_off, n))
            got = bytes(h.read(dst + d_off, n))
            want = payload[s_off:s_off + n]
            # this routine returns the advanced destination pointer, not dst
            ok = res.ok and got == want and res.ret == dst + d_off + n
            failures += 0 if ok else 1
            print(f"   {path_name} src+0x{s_off:<4x} dst+0x{d_off:<4x} len {n:<5d} "
                  f"{'OK' if ok else 'MISMATCH'}"
                  f"  ({res if not ok else 'r0=dst+len'})")
    new_traps = len(h.write_traps) - traps_before
    print(f"   write traps inside 0x{TRACE_BASE:08x}: {new_traps}"
          + (" (trap enabled)" if h.trap else " (trap disabled: pass --trap)"))
    # sweep every length 0..600 and a few large ones through the TCM entry
    swept = 0
    for n in list(range(0, 601)) + [1000, 2048, 4096, 0x2000]:
        h.write(dst, b"\xAA" * (n + 8))
        res = h.call(MEMCPY_TCM, (dst, src, n))
        swept += 1
        if not (res.ok and bytes(h.read(dst, n)) == payload[:n] and res.ret == dst + n):
            failures += 1
            print(f"   sweep FAILED at len {n}: {res}")
    print(f"   sweep: {swept} lengths (0..600 plus 1000/2048/4096/8192) through 0x01006C56")
    print(f"   result: {len(cases) * 2 - failures + swept}/{len(cases) * 2 + swept} copies verified")
    return failures == 0
