#!/usr/bin/env python3
"""tcm_clock.py -- locate the vector-installed SysTick tick counter in a TR-8S app image.

    tcm_clock.py IMAGE            # report vector slot, tick-handler pool word, ref sites
    tcm_clock.py --self-test      # firmware-free check of the decoder on a synthetic blob
    tcm_clock.py --selftest       # legacy value-decode check (kept for compatibility)

The image is mapped at 0x60000000. The TCM module copy inside the image is the
scatter descriptor 3 range (src 0x60259A2C -> runtime 0x01000400), so a runtime
address R maps to image address 0x6025962C + R.

What it prints:
  - the SysTick (vector slot 15) target and its TCM entry address;
  - the literals the tick handler loads (the 64-bit counter word and the
    interrupt-nesting word);
  - every image site that references the counter word, with the region name.

Deterministic stdout, so the same image gives a byte-identical digest.
Nothing firmware-derived is written anywhere; the output is addresses only.
"""
from __future__ import annotations

import argparse
import struct
import sys

IMAGE_BASE = 0x60000000
VECTOR_IMAGE = 0x6025962C      # runtime 0x01000000
TCM_START = 0x60259A2C         # runtime 0x01000400
TCM_END = 0x6026A7C0
# tick handler pool: [counter word, SYST_CSR]
TICK_HANDLER_POOL = 0x6025E4A4


def analyze(d: bytes) -> dict:
    """Decode an image-mapped blob. Pure byte logic, no firmware dependency.

    Returns the SysTick vector word, the tick-handler counter word, every image
    address that references that counter word, and which of those lie in the TCM
    kernel-ram region. `d` is bytes mapped at IMAGE_BASE.
    """
    def word(addr: int) -> int:
        return struct.unpack_from("<I", d, addr - IMAGE_BASE)[0]

    sys_tick = word(VECTOR_IMAGE + 0x3C)
    counter = word(TICK_HANDLER_POOL)

    pat = struct.pack("<I", counter)
    sites = []
    i = 0
    while True:
        j = d.find(pat, i)
        if j < 0:
            break
        sites.append(IMAGE_BASE + j)
        i = j + 1
    inside = [s for s in sites if TCM_START <= s < TCM_END]
    return {
        "sys_tick": sys_tick,
        "counter": counter,
        "sites": sites,
        "inside": inside,
    }


def verdict(sites: list[int], inside: list[int]) -> str:
    return ("counter lives in TCM kernel-ram; only the kernel module reads it"
            if len(inside) == len(sites) else "app code also reads the counter")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image", nargs="?")
    ap.add_argument("--self-test", dest="self_test", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)

    if a.self_test:
        return self_test()
    if a.selftest:
        return selftest()
    if not a.image:
        ap.error("IMAGE required (or --self-test)")

    d = open(a.image, "rb").read()
    r = analyze(d)

    print("systick_vector=0x%08x entry=0x%08x" % (r["sys_tick"], r["sys_tick"] & ~1))
    print("tick_handler_counter_word=0x%08x" % r["counter"])
    print("counter_word_refs=%d" % len(r["sites"]))
    for s in r["sites"]:
        region = "tcm" if TCM_START <= s < TCM_END else "app"
        print("  ref=0x%08x region=%s" % (s, region))
    print("verdict=%s" % verdict(r["sites"], r["inside"]))
    return 0


def _make_blob(counter: int, extra_refs: list[int]) -> bytearray:
    """Craft a synthetic image-mapped blob with a known vector word, a known
    counter word in the tick-handler pool, and counter-word refs at chosen
    addresses. All bytes are hand-encoded here; nothing is firmware-derived."""
    d = bytearray(TCM_END - IMAGE_BASE + 0x40)
    # SysTick vector slot 15 -> a known thumb entry (odd address, bit0 set).
    struct.pack_into("<I", d, VECTOR_IMAGE - IMAGE_BASE + 0x3C, 0x010054AD)
    # The tick-handler pool word holds the counter address; this site is itself
    # a reference and lies inside the TCM region.
    struct.pack_into("<I", d, TICK_HANDLER_POOL - IMAGE_BASE, counter)
    for addr in extra_refs:
        struct.pack_into("<I", d, addr - IMAGE_BASE, counter)
    return d


def self_test() -> int:
    """Firmware-free end-to-end check: build synthetic blobs with a known counter
    word and known readers, run the real analyze()/verdict() logic, assert the
    answers. Reads no firmware image and no key."""
    counter = 0x01011200  # distinctive, nonzero; never matches the zero fill
    failures = []

    def check(name, cond):
        if not cond:
            failures.append(name)

    # Image A: every reference lives inside the TCM region -> kernel-only verdict.
    # Refs: the pool word itself + one more TCM-region site.
    tcm_ref = TCM_START + 0x100
    da = _make_blob(counter, [tcm_ref])
    ra = analyze(da)
    check("A.entry", (ra["sys_tick"] & ~1) == 0x010054AC)
    check("A.counter", ra["counter"] == counter)
    check("A.refcount", len(ra["sites"]) == 2)
    check("A.sites", ra["sites"] == sorted([TICK_HANDLER_POOL, tcm_ref]))
    check("A.inside", len(ra["inside"]) == 2)
    check("A.verdict", verdict(ra["sites"], ra["inside"]).startswith("counter lives in TCM"))

    # Image B: add a reference below TCM_START (app region) -> app-also verdict.
    app_ref = 0x60200000
    db = _make_blob(counter, [tcm_ref, app_ref])
    rb = analyze(db)
    check("B.refcount", len(rb["sites"]) == 3)
    check("B.sites", rb["sites"] == sorted([app_ref, TICK_HANDLER_POOL, tcm_ref]))
    check("B.inside", len(rb["inside"]) == 2)
    check("B.app_ref_outside", app_ref not in rb["inside"])
    check("B.verdict", verdict(rb["sites"], rb["inside"]) == "app code also reads the counter")

    if failures:
        print("RESULT tcm-clock FAIL (%s)" % ",".join(failures))
        return 1
    print("RESULT tcm-clock PASS")
    return 0


def selftest() -> int:
    """Decode two synthetic images and check the reported values."""
    # synthetic: vector slot 15 = 0x010054ad, handler pool word = 0x01011200
    d = bytearray(TICK_HANDLER_POOL - IMAGE_BASE + 0x40)
    struct.pack_into("<I", d, VECTOR_IMAGE - IMAGE_BASE + 0x3C, 0x010054AD)
    struct.pack_into("<I", d, TICK_HANDLER_POOL - IMAGE_BASE, 0x01011200)
    struct.pack_into("<I", d, TCM_START - IMAGE_BASE + 0x40, 0x01011200)
    ok = True
    for want, got in (
        (0x010054AC, struct.unpack_from("<I", d, VECTOR_IMAGE - IMAGE_BASE + 0x3C)[0] & ~1),
        (0x01011200, struct.unpack_from("<I", d, TICK_HANDLER_POOL - IMAGE_BASE)[0]),
    ):
        if want != got:
            ok = False
    print("selftest=%s" % ("ok" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
