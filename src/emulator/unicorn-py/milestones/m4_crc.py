"""Milestone 4: firmware CRC helpers -> every .t8p CRC field valid."""
from __future__ import annotations

import hashlib
import os

import paths
from t8pcheck import parse as parse_t8p

from . import OUT_DIR
from targets.container import (TABLE_COUNTER, T8P_CONTAINER_CLOSE, T8P_CONTAINER_OPEN,
                               T8P_DATA_WRITE, T8P_ENTRY_DATA_CRC, T8P_ENTRY_SELF_CRC,
                               T8P_ENTRY_WRITE, T8P_HEADER_ENTRY_CRC, T8P_HEADER_SELF_CRC,
                               T8P_HEADER_WRITE, T8P_SEEK, T8P_TABLE, TONE_BUF, PCMT_BUF,
                               WAVE_BUF, WRITE_COUNTER, crc_calibration, fw_crc32,
                               prepare_container, prepare_payloads)
from targets.section_write import STAGING, T8P_WRITER, prepare_t8p_input
from targets.stream_table import STREAM_TABLE_INIT, attach_stream_device, install_stream_table
from harness.memory import SCRATCH_CTX, SCRATCH_INDEX, SCRATCH_PATH


def run(h, verbose=True):
    print("\n== milestone 4: firmware CRC helpers produce every .t8p CRC field ==")
    ok = True
    h.files.return_fp = True
    h.files.seek_enabled = True
    h.files.captured.clear()
    h.files.log.clear()
    h.files.writes = 0
    h.files.pos = 0
    h.crc_acc = 0
    h.crc_words = 0
    h.dev_bytes.clear()
    h.dev_calls.clear()

    # (1) the firmware installs its own container stream table, then gets a block device
    res, _before, objs = install_stream_table(h)
    print(f"   1. stream table init 0x{STREAM_TABLE_INIT:08x}: {res}")
    ok = ok and res.ok and all(objs)
    attach_stream_device(h)

    # (2) the firmware section builder appends its records through its own stream layer
    prepare_t8p_input(h)
    prepare_container(h)
    prepare_payloads(h)
    res_build = h.call(T8P_WRITER, (SCRATCH_CTX, SCRATCH_INDEX, 1), timeout_ms=20000)
    print(f"   2. section builder 0x{T8P_WRITER:08x}: {res_build}   "
          f"device-boundary: {len(h.dev_calls)} writes / {len(h.dev_bytes)} bytes")
    ok = ok and res_build.ok and len(h.dev_bytes) > 0

    # (3) open the container and rewind, exactly as 0x60011CD6 does
    res_open = h.call(T8P_CONTAINER_OPEN, (h.container, SCRATCH_PATH), timeout_ms=15000)
    res_seek0 = h.call(T8P_SEEK, (h.container + 4, 0, 0), timeout_ms=5000)
    h.write_u32(TABLE_COUNTER, 0)      # 0x60011D6C: str fp,[0x60257630]
    h.write_u32(WRITE_COUNTER, 0)      # 0x60011D8E: str r7,[0x60257638]
    print(f"   3. open 0x{T8P_CONTAINER_OPEN:08x}: {res_open}; seek 0: {res_seek0}")

    # (4) 0x6000CD7E(container, 6) builds + writes the 0x40-byte header (CRCs still 0)
    n_sections = 6
    res_hdr = h.call(T8P_HEADER_WRITE, (h.container, n_sections), timeout_ms=20000)
    print(f"   4. header writer 0x{T8P_HEADER_WRITE:08x}(container, {n_sections}): {res_hdr}")
    ok = ok and res_hdr.ok and res_hdr.ret == 0

    # (5) the six sections.  Per section the firmware's own writer does:
    #     0x6000CE42 entry -> 0x6000CF3E payload -> seek back to entry+0x18 ->
    #     CRC engine -> 0x6000CEFC data CRC -> 0x6000CE9C entry self-CRC -> seek to end.
    tags = [h.read_u32(T8P_TABLE + 4 + 0x14 * k) for k in range(6)]
    strides = [h.read_u32(T8P_TABLE + 4 + 0x14 * k + 0xC) for k in range(6)]
    plan = [("NAME", STAGING, 0x10), ("PTN ", STAGING, 0x5FB8), ("KIT ", STAGING, 0x520),
            ("TONE", TONE_BUF, 0x24), ("PCMT", PCMT_BUF, 0x40), ("WAVE", WAVE_BUF, 0x20010)]
    print("   5. per-section writer path (entry, payload, seek, CRC, patch, seek):")
    for k, (name, buf, size) in enumerate(plan):
        stride = strides[k]
        count = size // stride if stride else 1
        res_e = h.call_stack(T8P_ENTRY_WRITE, (h.container, k, tags[k], 0),
                             (size, count, stride), timeout_ms=15000)
        res_d = h.call(T8P_DATA_WRITE, (h.container, buf, size), timeout_ms=20000)
        end = h.read_u32(WRITE_COUNTER)
        patch_at = (end - size - 8) & 0xFFFFFFFF       # entry_start + 0x18
        res_s1 = h.call(T8P_SEEK, (h.container + 4, patch_at, 0), timeout_ms=5000)
        crc = fw_crc32(h, buf, size)
        res_c1 = h.call(T8P_ENTRY_DATA_CRC, (h.container, k, crc), timeout_ms=5000)
        res_c2 = h.call(T8P_ENTRY_SELF_CRC, (h.container, k), timeout_ms=5000)
        res_s2 = h.call(T8P_SEEK, (h.container + 4, end, 0), timeout_ms=5000)
        good = all(r.ok and r.ret == 0 for r in (res_e, res_d, res_s1, res_c1, res_c2, res_s2))
        ok = ok and good
        print(f"      [{k}] {name} size=0x{size:<6x} count={count:<3d} stride=0x{stride:<6x} "
              f"crc=0x{crc:08x} patch@0x{patch_at:x} "
              f"{'ok' if good else 'FAILED'}")

    # (6) 0x60011DF0: seek to 0x38, then the two header CRC helpers
    res_s3 = h.call(T8P_SEEK, (h.container + 4, 0x38, 0), timeout_ms=5000)
    res_h38 = h.call(T8P_HEADER_ENTRY_CRC, (h.container, n_sections), timeout_ms=10000)
    res_h3c = h.call(T8P_HEADER_SELF_CRC, (h.container,), timeout_ms=10000)
    print(f"   6. header CRCs: seek 0x38: {res_s3}")
    print(f"      0x{T8P_HEADER_ENTRY_CRC:08x}(container, {n_sections}) -> header+0x38: {res_h38}")
    print(f"      0x{T8P_HEADER_SELF_CRC:08x}(container) -> header+0x3C: {res_h3c}")
    ok = ok and res_h38.ok and res_h38.ret == 0 and res_h3c.ok and res_h3c.ret == 0

    # (7) close
    res_close = h.call(T8P_CONTAINER_CLOSE, (h.container,), timeout_ms=15000)
    print(f"   7. close 0x{T8P_CONTAINER_CLOSE:08x}: {res_close}")

    data = bytes(h.files.captured)
    out_path = os.path.join(OUT_DIR, "m4_capture.t8p")
    with open(out_path, "wb") as fh:
        fh.write(data)
    print(f"   8. file API: {len(h.files.log)} calls; captured {len(data)} bytes "
          f"(0x{len(data):x}) sha256 {hashlib.sha256(data).hexdigest()}")
    for op, detail in h.files.log[:12]:
        print(f"      {op}: {detail}")
    print(f"      ... ({len(h.files.log)} total)")
    print(h.hexdump(data[:0x40]))
    print("      note: header 0x20..0x2B are the three words 0x6000CDB8 reads from the runtime")
    print("            table at 0x6025C3E4+0x14; that table is in BSS (zeroed) and is filled by")
    print("            firmware init this harness does not run, so they are zero here.")

    # (8) independent verification of every CRC field with zlib (not the emulator)
    print("   9. verification (zlib, independent of the emulated firmware):")
    ok = verify_t8p(data) and ok
    print(f"   file written to {out_path}")
    ref = paths.EXPORT_PATTERN
    if os.path.isfile(ref):
        print("  10. calibration: the same firmware CRC engine over the shipped export:")
        ok = crc_calibration(h, ref) and ok
    print(f"   RESULT: {'PASS' if ok else 'FAIL'}")
    return ok


def verify_t8p(data):
    """Independent CRC verdict for a container, using tools/emu/t8pcheck.py."""
    info = parse_t8p(data)
    ok = info["h38_ok"] and info["h3c_ok"] and info["size_ok"]
    print(f"      header 0x38=0x{info['h38']:08x} 0x3C=0x{info['h3c']:08x} "
          f"sections={info['count']}")
    for s in info["sections"]:
        ok = ok and s["data_ok"] and s["entry_ok"] and not s["truncated"]
        print(f"      {s['tag']} @0x{s['offset']:06x} size 0x{s['size']:06x} "
              f"data-crc {'OK' if s['data_ok'] else 'MISMATCH'} "
              f"entry-crc {'OK' if s['entry_ok'] else 'MISMATCH'}")
    print(f"      header 0x38 vs CRC32(entries): {'OK' if info['h38_ok'] else 'MISMATCH'}")
    print(f"      header 0x3C vs CRC32(header[0:0x3C]): "
          f"{'OK' if info['h3c_ok'] else 'MISMATCH'}")
    print(f"      end offset 0x{info['end']:x} == file size 0x{len(data):x}: "
          f"{info['size_ok']}")
    return ok
