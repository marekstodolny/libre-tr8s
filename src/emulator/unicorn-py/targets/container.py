"""Container writer sequence: open, header, entry, payload, CRC fields, close.

The container's CRC fields are produced by the firmware's own helpers on the in-band writer
0x60011CD6 (see analysis/emulator-crcs.md for the call sites):
  header +0x38 <- 0x6000CE14(container, n)   -> 0x6000D0EA(header, entrybuf, n*0x20)
  header +0x3C <- 0x6000CDF6(container)      -> 0x6000D138(header) -> 0x6000D112(header, 0x3C)
  entry  +0x18 <- 0x6000CEFC(container, i, crc)   (crc from the engine below)
  entry  +0x1C <- 0x6000CE9C(container, i)   -> 0x6000D1D2(entry)  (crc over entry[0:0x1C])
"""
from __future__ import annotations

import struct

from harness.devices import CONTAINER_NAME, VT_BUF_STUB, VT_NAME_STUB

from harness.memory import SCRATCH_PATH
from fwprofile import module_profile as _profile
_P = _profile("targets.container")
COUNTER_MID = _P["COUNTER_MID"]
CRC_TEST_BUF = _P["CRC_TEST_BUF"]
WRITER_BUSY = _P["WRITER_BUSY"]

T8P_CONTAINER_OPEN = _P["T8P_CONTAINER_OPEN"]
T8P_CONTAINER_CLOSE = _P["T8P_CONTAINER_CLOSE"]
T8P_HEADER_WRITE = _P["T8P_HEADER_WRITE"]
T8P_ENTRY_WRITE = _P["T8P_ENTRY_WRITE"]
T8P_CTX_WRITE = _P["T8P_CTX_WRITE"]
T8P_TABLE = _P["T8P_TABLE"]
T8P_TAGS = [("NAME", 0x10, 0x17), ("PTN ", 0x5FB8, 0x17), ("KIT ", 0x520, 0x13),
            ("TONE", 0x24, 0x27), ("PCMT", 0x40, 0x27), ("WAVE", 0x00, 0x27)]
CONTAINER_OBJ = _P["CONTAINER_OBJ"]
CONTAINER_VT = _P["CONTAINER_VT"]

# -- the CRC engine the writer calls -----------------------------------------------------------
FW_CRC_INIT = _P["FW_CRC_INIT"]
FW_CRC_UPDATE = _P["FW_CRC_UPDATE"]
FW_CRC_FINAL = _P["FW_CRC_FINAL"]
FW_CRC_FREE = _P["FW_CRC_FREE"]
CRC_CTX = _P["CRC_CTX"]
T8P_DATA_WRITE = _P["T8P_DATA_WRITE"]
T8P_SEEK = _P["T8P_SEEK"]
T8P_HEADER_ENTRY_CRC = _P["T8P_HEADER_ENTRY_CRC"]
T8P_HEADER_SELF_CRC = _P["T8P_HEADER_SELF_CRC"]
T8P_ENTRY_DATA_CRC = _P["T8P_ENTRY_DATA_CRC"]
T8P_ENTRY_SELF_CRC = _P["T8P_ENTRY_SELF_CRC"]
TONE_BUF = _P["TONE_BUF"]
PCMT_BUF = _P["PCMT_BUF"]
WAVE_BUF = _P["WAVE_BUF"]
WRITE_COUNTER = _P["WRITE_COUNTER"]
TABLE_COUNTER = _P["TABLE_COUNTER"]


def prepare_container(h):
    """Synthesise the container object 0x6000CD38/0x6000CD7E/0x6000CE42 operate on.

    The real one is the static 0x60866020 that 0x6000B24A installs at ctx+0x10C; it is in
    BSS (zeroed) and its constructor is part of the export task we do not run.  Only two
    fields are needed by the code under test:
        container+0x00 -> vtable; vt[0]() = magic string, vt[1]() = 0x20-byte entry buffer
        container+0x04 -> FILE*, written by 0x6000CD38 itself
        container+0x10C .. +0x14C : 0x40-byte header staging
        container+0x14C .. +0x26C : 6 x 0x20-byte entry staging; vt[1] indexes this array,
                                    which is what lets 0x6000CE14 CRC the whole table
    """
    h.container = CONTAINER_OBJ
    h.write(CONTAINER_OBJ, b"\x00" * 0x240)     # +0x10C header .. +0x14C + 6*0x20 entries
    h.write(CONTAINER_VT, b"\x00" * 0x40)
    h.write_u32(CONTAINER_OBJ, CONTAINER_VT)
    h.write_u32(CONTAINER_VT + 0, VT_NAME_STUB | 1)
    h.write_u32(CONTAINER_VT + 4, VT_BUF_STUB | 1)
    h.write(CONTAINER_NAME, b"T8P \x00")
    h.write(WRITER_BUSY, b"\x00")           # "writer busy" flag checked at 0x6000CD80
    h.write(TABLE_COUNTER, b"\x00" * 4)       # byte counters 0x6000CDE2.. used for offsets
    h.write(COUNTER_MID, b"\x00" * 4)
    h.write(WRITE_COUNTER, b"\x00" * 4)


def prepare_payloads(h):
    """One synthesised record per section family, so every section carries data.

    NAME/PTN/KIT read the synthetic staging record exactly as m3 does.  TONE/PCMT/WAVE have
    no records in the synthetic input (m3 writes them with size 0, which leaves the data CRC
    at 0 = "not computed"), so one record each is laid out here, using the record layouts in
    analysis/wave_container.md.  This is input data, not CRC state: the CRC bytes written into
    the container all come from firmware code.
    """
    tone = bytearray(0x24)
    tone[0:16] = b"US1 SILENCE     "
    struct.pack_into("<H", tone, 0x10, 0x0200)          # category 0 = US, "US 1"
    h.write(TONE_BUF, bytes(tone))
    pcmt = bytearray(0x40)
    struct.pack_into("<7I", pcmt, 0x00, 0x00D00000, 0x00D10000, 0x00010000, 0,
                     0, 0x7FFF, 44100)                   # start/end/plane/0/loop s/e/rate
    struct.pack_into("<I", pcmt, 0x1C, 0x1202)
    h.write(PCMT_BUF, bytes(pcmt))
    wave = bytearray(0x20010)                            # one SMPL block, 0x20000 alloc
    wave[0:4] = b"SMPL"
    struct.pack_into("<I", wave, 4, 0x20000)
    h.write(WAVE_BUF, bytes(wave))


def fw_crc32(h, ptr, length, ctx=CRC_CTX):
    """CRC32 of `length` bytes at `ptr`, computed by the firmware's own CRC engine.

    0x0100CF78 reset -> 0x0100CFBA update(ptr,len) -> 0x0100CFD0 read -> 0x0100CFAA release.
    The engine is 4-byte granular (0x0100CFBA does `lsrs r2,r2,#2`), so lengths must be a
    multiple of 4 -- exactly the constraint the firmware's own callers satisfy (0x1C, 0x3C,
    0x20*n, and the section strides).
    """
    results = [h.call(FW_CRC_INIT, (ctx,), timeout_ms=5000),
               h.call(FW_CRC_UPDATE, (ctx, ptr, length & 0xFFFFFFFF), timeout_ms=5000)]
    final = h.call(FW_CRC_FINAL, (ctx,), timeout_ms=5000)
    results.append(final)
    results.append(h.call(FW_CRC_FREE, (ctx,), timeout_ms=5000))
    for r in results:
        if not r.ok:
            raise RuntimeError(f"firmware CRC engine failed: {r}")
    return final.ret


def crc_calibration(h, path):
    """Point the same firmware CRC engine at the shipped export and compare its stored fields.

    This is the evidence that the synthesised peripheral model is right: the values the
    firmware's own helpers store must equal the bytes a real unit stored in its export.
    """
    ref = open(path, "rb").read()
    count = struct.unpack_from("<I", ref, 8)[0]
    off, entries = 0x40, b""
    for _ in range(count):
        size = struct.unpack_from("<I", ref, off + 8)[0]
        entries += ref[off:off + 0x20]
        off += 0x20 + size
    first = ref[0x40:0x60]
    first_size = struct.unpack_from("<I", first, 8)[0]
    cases = [("header 0x38 (entry table)", entries, struct.unpack_from("<I", ref, 0x38)[0]),
             ("header 0x3C (header[0:0x3C])", ref[:0x3C], struct.unpack_from("<I", ref, 0x3C)[0]),
             ("entry[0] +0x1C (self)", first[:0x1C], struct.unpack_from("<I", first, 0x1C)[0]),
             ("entry[0] +0x18 (NAME data)", ref[0x60:0x60 + first_size],
              struct.unpack_from("<I", first, 0x18)[0])]
    all_ok = True
    for label, buf, stored in cases:
        h.write(CRC_TEST_BUF, buf)
        got = fw_crc32(h, CRC_TEST_BUF, len(buf))
        all_ok = all_ok and got == stored
        print(f"      {label:28} firmware=0x{got:08x} shipped=0x{stored:08x} "
              f"{'OK' if got == stored else 'MISMATCH'}")
    return all_ok


def container_write(h, plan):
    """m4's container sequence, with an explicit payload buffer per section.

    `plan` is [(name, buffer address, size)] in table order; count/stride come from the
    firmware's own tag table.  Every byte of the file, including all four CRC fields, is
    written by firmware code -- only *which* buffer to hand the writer is the caller's.
    """
    steps = []
    res_open = h.call(T8P_CONTAINER_OPEN, (h.container, SCRATCH_PATH), timeout_ms=15000)
    res_seek = h.call(T8P_SEEK, (h.container + 4, 0, 0), timeout_ms=5000)
    h.write_u32(TABLE_COUNTER, 0)
    h.write_u32(WRITE_COUNTER, 0)
    res_hdr = h.call(T8P_HEADER_WRITE, (h.container, 6), timeout_ms=20000)
    ok = res_open.ok and res_open.ret == 0 and res_hdr.ok and res_hdr.ret == 0
    steps.append(("open+seek+header", ok))
    tags = [h.read_u32(T8P_TABLE + 4 + 0x14 * k) for k in range(6)]
    strides = [h.read_u32(T8P_TABLE + 4 + 0x14 * k + 0xC) for k in range(6)]
    for k, (name, buf, size) in enumerate(plan):
        stride = strides[k]
        count = size // stride if stride else 1
        res_e = h.call_stack(T8P_ENTRY_WRITE, (h.container, k, tags[k], 0),
                             (size, count, stride), timeout_ms=15000)
        res_d = h.call(T8P_DATA_WRITE, (h.container, buf, size), timeout_ms=20000)
        end = h.read_u32(WRITE_COUNTER)
        patch_at = (end - size - 8) & 0xFFFFFFFF        # entry_start + 0x18
        res_s1 = h.call(T8P_SEEK, (h.container + 4, patch_at, 0), timeout_ms=5000)
        crc = fw_crc32(h, buf, size)
        res_c1 = h.call(T8P_ENTRY_DATA_CRC, (h.container, k, crc), timeout_ms=5000)
        res_c2 = h.call(T8P_ENTRY_SELF_CRC, (h.container, k), timeout_ms=5000)
        res_s2 = h.call(T8P_SEEK, (h.container + 4, end, 0), timeout_ms=5000)
        good = all(r.ok and r.ret == 0 for r in (res_e, res_d, res_s1, res_c1, res_c2, res_s2))
        ok = ok and good
        steps.append((f"[{k}] {name} size 0x{size:x}", good))
    res_s3 = h.call(T8P_SEEK, (h.container + 4, 0x38, 0), timeout_ms=5000)
    res_h38 = h.call(T8P_HEADER_ENTRY_CRC, (h.container, 6), timeout_ms=10000)
    res_h3c = h.call(T8P_HEADER_SELF_CRC, (h.container,), timeout_ms=10000)
    res_close = h.call(T8P_CONTAINER_CLOSE, (h.container,), timeout_ms=15000)
    ok = ok and res_s3.ok and res_h38.ok and res_h38.ret == 0
    ok = ok and res_h3c.ok and res_h3c.ret == 0 and res_close.ok
    steps.append(("header CRCs + close", ok))
    return ok, bytes(h.files.captured), steps
