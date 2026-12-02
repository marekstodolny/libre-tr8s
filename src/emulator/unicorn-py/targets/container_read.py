"""The .t8p import path: reader, per-family wrappers, and the record copy helper.

0x60089760 / 0x600899D0 / 0x60089B26 are the *interior* `bl 0x6000C7C2` sites (+0x14) of
three byte-identical wrappers; the family comes from the job object's vtable.
"""
from __future__ import annotations

import struct

from harness.memory import IMAGE_BASE
from targets.container import CONTAINER_OBJ, prepare_container

from harness.memory import SCRATCH_PATH
from targets.container import WRITER_BUSY
from fwprofile import module_profile as _profile
_P = _profile("targets.container_read")

T8P_READER = _P["T8P_READER"]
T8P_HEADER_VERIFY = _P["T8P_HEADER_VERIFY"]
T8P_ENTRY_VERIFY = _P["T8P_ENTRY_VERIFY"]
T8P_TABLE_VERIFY = _P["T8P_TABLE_VERIFY"]
JOB_OPEN = _P["JOB_OPEN"]
JOB_CLASS = list(_P["JOB_CLASS"])
T8P_JOB = _P["T8P_JOB"]
REAL_CONTAINER_VT = _P["REAL_CONTAINER_VT"]
PTN_RECORD_READ = _P["PTN_RECORD_READ"]
PTN_BANK = _P["PTN_BANK"]
JOB_STEP = _P["JOB_STEP"]
KIT_BANK_T8K = _P["KIT_BANK_T8K"]


def read_back(h, payload):
    """Hand `payload` to the firmware's own container reader and return its status."""
    prepare_container(h)
    h.files.return_fp = True
    h.files.seek_enabled = True
    h.files.log.clear()
    h.files.loads = 0
    h.files.writes = 0
    h.files.load_file(payload)
    return h.call(T8P_READER, (h.container, SCRATCH_PATH), timeout_ms=30000)


def import_job(h, vtable, container=CONTAINER_OBJ):
    """The minimum transfer-job object the wrappers at 0x6008974C/0x600899BC/0x60089B12 use.

    Fields read from the code: +0 vtable, +4 error object, +8 path (also the argument to
    0x6000C7C2), +0x110 container object, +0x118 "open" flag, +0x119 cleared on open.
    """
    h.container = container
    h.write(container, b"\x00" * 0x400)
    h.write_u32(container, REAL_CONTAINER_VT)     # the real .t8p container vtable
    h.write(WRITER_BUSY, b"\x00")                  # 0x6000C64C's "container busy" byte
    h.write(T8P_JOB, b"\x00" * 0x140)
    h.write_u32(T8P_JOB, vtable)
    h.write_u32(T8P_JOB + 0x110, container)
    h.write_u32(T8P_JOB + 8, SCRATCH_PATH)     # path, also what 0x600895C4 passes on
    h.write(SCRATCH_PATH, b"tr8s_ptn.t8p\x00")
    return T8P_JOB


def thumb_bl_target(h, addr):
    """Decode the Thumb-2 BL at `addr` in the image and return its target address."""
    off = addr - IMAGE_BASE
    hw1, hw2 = struct.unpack_from("<HH", h.image, off)
    if (hw1 & 0xF800) != 0xF000 or not (hw2 & 0x8000):
        raise ValueError(f"0x{addr:08x} is not a Thumb-2 BL ({hw1:04x} {hw2:04x})")
    s = (hw1 >> 10) & 1
    j1, j2 = (hw2 >> 13) & 1, (hw2 >> 11) & 1
    i1, i2 = 1 - (j1 ^ s), 1 - (j2 ^ s)
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
    if s:
        imm -= 1 << 25
    return (addr + 4 + imm) & 0xFFFFFFFF
