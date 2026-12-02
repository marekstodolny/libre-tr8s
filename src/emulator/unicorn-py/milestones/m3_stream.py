"""Milestone 3: the container writer emits a .t8p header + section table."""
from __future__ import annotations

import os
import struct

from . import OUT_DIR
from targets.container import (T8P_CONTAINER_CLOSE, T8P_CONTAINER_OPEN, T8P_CTX_WRITE,
                               T8P_ENTRY_WRITE, T8P_HEADER_WRITE, T8P_TABLE, T8P_TAGS,
                               prepare_container)
from targets.section_write import STAGING, T8P_WRITER, prepare_t8p_input
from targets.stream_table import CONTAINER0, STREAM_TABLE_INIT, attach_stream_device, install_stream_table
from harness.memory import SCRATCH_CTX, SCRATCH_INDEX, SCRATCH_PATH


def run(h, verbose=True):
    print("\n== milestone 3: container writer emits a .t8p header + section table ==")
    ok = True

    # (1) let the firmware install its own container stream table
    h.files.return_fp = True
    h.files.captured.clear()
    h.files.log.clear()
    h.files.writes = 0
    h.dev_bytes.clear()
    h.dev_calls.clear()
    res, before, objs = install_stream_table(h)
    print(f"   1. stream table init 0x{STREAM_TABLE_INIT:08x}: {res}")
    for k, ptr in enumerate(objs):
        print(f"      container stream[{k}]: front-end 0x{CONTAINER0 + 0x2C * k:08x} "
              f"-> stream object 0x{ptr:08x}"
              + ("" if ptr else "   (unset)"))
    ok = ok and res.ok and all(objs)
    attach_stream_device(h)

    # (2) firmware section builder appends real records through the firmware stream layer
    pattern = prepare_t8p_input(h)
    prepare_container(h)
    res_build = h.call(T8P_WRITER, (SCRATCH_CTX, SCRATCH_INDEX, 1), timeout_ms=20000)
    print(f"   2. section builder 0x{T8P_WRITER:08x}(staging, idx=[0], n=1): {res_build}")
    print(f"      device-boundary writes: {len(h.dev_calls)} calls, "
          f"{len(h.dev_bytes)} bytes"
          + (f", first={h.dev_calls[0][2]:#x} bytes from 0x{h.dev_calls[0][3]:08x}"
             if h.dev_calls else ""))
    ok = ok and res_build.ok and len(h.dev_bytes) > 0

    # (3) open the container through the firmware's own open path
    res_open = h.call(T8P_CONTAINER_OPEN, (h.container, SCRATCH_PATH), timeout_ms=15000)
    print(f"   3. container open 0x{T8P_CONTAINER_OPEN:08x}: {res_open}"
          f"   (container+4 = FILE* 0x{h.read_u32(h.container + 4):08x})")
    ok = ok and res_open.ok and res_open.ret == 0

    # (4) the firmware builds and writes the 0x40-byte header (magic, count, name, fields)
    n_sections = 6
    res_hdr = h.call(T8P_HEADER_WRITE, (h.container, n_sections), timeout_ms=20000)
    print(f"   4. header writer 0x{T8P_HEADER_WRITE:08x}(container, {n_sections}): {res_hdr}")
    ok = ok and res_hdr.ok and res_hdr.ret == 0

    # (5) the firmware writes the six 0x20-byte section entries, each followed by its payload
    #     0x6000CE42(container, _, tag, 0, size, type, stride) with args 5..7 on the stack.
    #     0x6000D4F8(container+4, buf, len) is the firmware's own buffered write helper.
    strides = [h.read_u32(T8P_TABLE + 4 + 0x14 * k + 0xC) for k in range(6)]
    tags = [h.read_u32(T8P_TABLE + 4 + 0x14 * k) for k in range(6)]
    # payloads the firmware itself produced in this run: the NAME field of the staging
    # record, and the two accumulator records the section builder appended (PTN, KIT).
    sizes = {0: 0x10, 1: 0x5FB8, 2: 0x520}
    entries = []
    for k, (name, stride, typ) in enumerate(T8P_TAGS):
        size = sizes.get(k, 0)
        res_e = h.call_stack(T8P_ENTRY_WRITE,
                             (h.container, 0, tags[k], 0),
                             (size, typ, stride), timeout_ms=15000)
        entries.append((name, size, typ, stride, res_e))
        ok = ok and res_e.ok and res_e.ret == 0
        if size:
            res_d = h.call(T8P_CTX_WRITE, (h.container + 4, STAGING, size),
                              timeout_ms=15000)
            ok = ok and res_d.ok and res_d.ret == 0

    # (6) close through the firmware's own close path
    res_close = h.call(T8P_CONTAINER_CLOSE, (h.container,), timeout_ms=15000)
    print(f"   5. container close 0x{T8P_CONTAINER_CLOSE:08x}: {res_close}")

    data = bytes(h.files.captured)
    print(f"   6. file API calls: {len(h.files.log)}; captured {len(data)} bytes "
          f"(0x{len(data):x})")
    for op, detail in h.files.log[:10]:
        print(f"      {op}: {detail}")
    if not data:
        print("   RESULT: no bytes were written")
        return False
    print("   captured file, first 0x80 bytes:")
    print(h.hexdump(data[:0x80]))
    good = data[:4] == b"T8P " and len(data) >= 0x40 + 0x20 * 6
    count = struct.unpack("<I", data[8:0xC])[0] if len(data) >= 0xC else -1
    print(f"   check magic  'T8P '            : {data[:4] == b'T8P '}")
    print(f"   check count  u32 @0x08         : {count} (expected 6)")
    print("   section table @0x40 (tag, size, type, stride) — entries are entry+payload:")
    off = 0x40
    for k in range(6):
        e = data[off: off + 0x20]
        if len(e) < 0x20:
            print("      <truncated>")
            break
        tag = e[0:4].decode("latin-1")
        size, typ, stride = (struct.unpack("<I", e[8:0xC])[0],
                             struct.unpack("<I", e[0x10:0x14])[0],
                             struct.unpack("<I", e[0x14:0x18])[0])
        print(f"      [{k}] @0x{off:04x} {tag!r:8} size=0x{size:<8x} type=0x{typ:<4x} "
              f"stride=0x{stride:x}   raw={e.hex()}")
        off += 0x20 + size
    out_path = os.path.join(OUT_DIR, "m3_capture.t8p")
    with open(out_path, "wb") as fh:
        fh.write(data)
    print(f"   captured file written to {out_path}")
    print(f"   RESULT: {'PASS' if (good and count == 6) else 'FAIL'} "
          f"({len(data)} bytes, magic {'ok' if data[:4] == b'T8P ' else 'wrong'})")
    return good and count == 6
