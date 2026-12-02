"""Memory map construction: image, TCM, BSS zeroing, SRAM, scratch, stack.

Addresses are device addresses, not file offsets.  Initialisation order matters and mirrors the
scatter table: the image is written first, the TCM is built *from the image bytes*, then
0x6025962C..0x60BFFF28 is zeroed (that range covers the TCM copy source at the end of the image,
exactly as on the device).
"""
from __future__ import annotations

from unicorn import UC_PROT_ALL

from fwprofile import module_profile as _profile
_P = _profile("harness.memory")
SCRATCH_CTX = _P["SCRATCH_CTX"]
SCRATCH_INDEX = _P["SCRATCH_INDEX"]
SCRATCH_PATH = _P["SCRATCH_PATH"]

# ---------------------------------------------------------------------------------------------
# Address map (all values are device addresses, not file offsets)
# ---------------------------------------------------------------------------------------------
IMAGE_BASE = _P["IMAGE_BASE"]
IMAGE_SIZE = 0x26AFC0
SDRAM_SPAN = 0x00C00000            # 0x60000000..0x60C00000: image, BSS, data banks, buffers
TCM_BASE = _P["TCM_BASE"]
TCM_SEGMENTS = list(_P["TCM_SEGMENTS"])
TCM_SIZE = 0x20000
BSS_START = _P["BSS_START"]
BSS_END = _P["BSS_END"]

SRAM_BASE = _P["SRAM_BASE"]
SRAM_SIZE = _P["SRAM_SIZE"]
STACK_TOP = _P["STACK_TOP"]
HEAP_BASE = _P["HEAP_BASE"]

TRACE_BASE = _P["TRACE_BASE"]
TRACE_SIZE = _P["TRACE_SIZE"]
RET_MAGIC = _P["RET_MAGIC"]

# The CRC peripheral's register page is part of the map; devices.py models its semantics.
CRC_DEV = _P["CRC_DEV"]


def align_up(v, a=0x1000):
    return (v + a - 1) & ~(a - 1)


def load_image(image_path):
    """Read the image read-only and check it has the size the address map claims."""
    image = open(image_path, "rb").read()
    if len(image) != IMAGE_SIZE:
        raise SystemExit(f"unexpected image size 0x{len(image):x} (expected 0x{IMAGE_SIZE:x})")
    return image


def load_tcm(image, tcm_path=None):
    if tcm_path:
        tcm = open(tcm_path, "rb").read()
    else:
        tcm = b"".join(image[src - IMAGE_BASE: src - IMAGE_BASE + n]
                       for src, _dst, n in TCM_SEGMENTS)
    if len(tcm) != 70236:
        raise SystemExit(f"TCM image is {len(tcm)} bytes, expected 70236")
    return tcm


def map_image(uc, image, tcm):
    uc.mem_map(IMAGE_BASE, align_up(SDRAM_SPAN), UC_PROT_ALL)
    uc.mem_map(TCM_BASE, TCM_SIZE, UC_PROT_ALL)
    uc.mem_map(SRAM_BASE, SRAM_SIZE, UC_PROT_ALL)
    uc.mem_map(TRACE_BASE, TRACE_SIZE, UC_PROT_ALL)
    uc.mem_map(CRC_DEV, 0x1000, UC_PROT_ALL)          # CRC peripheral page (synthesised)
    uc.mem_write(IMAGE_BASE, image)
    uc.mem_write(TCM_BASE, tcm)
    uc.mem_write(BSS_START, b"\x00" * (BSS_END - BSS_START))   # scatter entry [7]
