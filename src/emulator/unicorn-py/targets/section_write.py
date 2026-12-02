"""The firmware's section builder 0x6000FA76 and the staging input it reads."""
from __future__ import annotations

from harness.memory import SCRATCH_CTX, SCRATCH_INDEX, SCRATCH_PATH
from fwprofile import module_profile as _profile
_P = _profile("targets.section_write")
PTN_DESCRIPTORS = _P["PTN_DESCRIPTORS"]

STAGING = _P["STAGING"]
CONTAINER = _P["CONTAINER"]
T8P_WRITER = _P["T8P_WRITER"]
T8P_SECTION_PTN = _P["T8P_SECTION_PTN"]
PTN_RECORD = 0x5FB8                # one pattern record, the PTN section stride


def prepare_t8p(h):
    """Zero the container + scratch structs, put a synthetic pattern in the staging bank."""
    h.write(CONTAINER, b"\x00" * 0x400)
    h.write(SCRATCH_CTX, b"\x00" * 0x200)          # scratch struct + index array + name
    pattern = bytearray(0x5FB8)
    for i in range(0x5FB8):
        pattern[i] = (i * 31 + 0x40) & 0xFF
    pattern[0x12] = 1        # pattern number field read by the writer (1..0x80)
    pattern[0x72] = 1        # "pattern valid" field read by the writer
    # 0x6000F986 scans 11 descriptors at 0x6083E978 (stride 0x34); each one's first u16 is
    # used as a bit index in a 0x400-bit set, so give it values in that range.
    for k in range(11):
        off = PTN_DESCRIPTORS - STAGING + k * 0x34
        pattern[off:off + 2] = (0x270 + k).to_bytes(2, "little")
    h.write(STAGING, bytes(pattern))
    h.write(SCRATCH_INDEX, bytes([0]))               # index array: {pattern 0}
    h.write(SCRATCH_PATH, b"tr8s_ptn.t8p\x00")      # synthetic filename
    h.files.captured.clear()
    h.files.log.clear()
    h.files.writes = 0
    h.sink_bytes.clear()
    h.sink_calls.clear()
    return pattern


def prepare_t8p_input(h):
    """Synthetic single-pattern input: staging record, index array, container filename."""
    h.write(SCRATCH_CTX, b"\x00" * 0x200)
    h.write(SCRATCH_PATH, b"tr8s_ptn.t8p\x00")
    h.write(SCRATCH_INDEX, bytes([0]))
    pattern = bytearray(0x5FB8)
    for i in range(0x5FB8):
        pattern[i] = (i * 31 + 0x40) & 0xFF
    pattern[0x12] = 1        # pattern number (1..0x80)
    pattern[0x72] = 1        # "pattern valid" flag
    for k in range(11):      # 11 descriptors at staging+0x184, stride 0x34
        off = PTN_DESCRIPTORS - STAGING + k * 0x34
        pattern[off:off + 2] = (0x270 + k).to_bytes(2, "little")
    h.write(STAGING, bytes(pattern))
    return pattern


def stage_records(h, records, slots):
    """Write `records` into the staging bank at the slots the index array will name.

    0x6000FA76 reads the index array byte `k` and appends `0x6083E7F4 + k*0x5FB8`, so slot
    `k` must hold the record the firmware is being asked to append.
    """
    h.write(SCRATCH_CTX, b"\x00" * 0x200)      # ctx struct + index array + filename
    h.write(SCRATCH_PATH, b"tr8s_ptn.t8p\x00")
    h.write(SCRATCH_INDEX, bytes(slots))
    for rec, slot in zip(records, slots):
        h.write(STAGING + slot * PTN_RECORD, rec)


def fw_append(h, count):
    """Run the firmware's section builder 0x6000FA76 over `count` staged records.

    Returns (CallResult, PTN-stream device calls, the bytes those calls handed over).  The
    bytes are read as `src + offset`, the staging-bank addressing the builder itself sets up.
    """
    h.dev_bytes.clear()
    h.dev_calls.clear()
    res = h.call(T8P_WRITER, (SCRATCH_CTX, SCRATCH_INDEX, count), timeout_ms=30000)
    calls = [c for c in h.dev_calls if c[0] == h.ptn_stream]
    acc = bytearray()
    for _stream, offset, size, src in calls:
        acc += bytes(h.read((src + offset) & 0xFFFFFFFF, size))
    return res, calls, bytes(acc)
