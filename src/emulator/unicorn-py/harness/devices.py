"""Synthesised peripherals, devices and object stubs.

* the CRC block at 0x40105000.  The CRC arithmetic itself is a *hardware* block: 0x0100CF78
  resets it, 0x0100CFBA feeds it one u32 per data word through 0x40105000, 0x0100CFD0 reads the
  result from 0x40105080.
* the block-device sink the container writer appends through, and the stream device handed to the
  firmware's own stream layer.
* the container vtable leaves (vt[0] name string, vt[1] indexed 0x20-byte entry slot).  They live
  here because they must be installed before any target module runs, and harness/ may not import
  targets/ (the dependency direction is milestones -> targets -> harness).
"""
from __future__ import annotations

import struct
import zlib

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
)

from .memory import CRC_DEV

from fwprofile import module_profile as _profile
_P = _profile("harness.devices")

# ---------------------------------------------------------------------------------------------
# Synthesised stream objects / devices
# ---------------------------------------------------------------------------------------------
SINK = _P["SINK"]
SINK_DEV = _P["SINK_DEV"]
SINK_WRITE_STUB = _P["SINK_WRITE_STUB"]
STREAM_DEV = _P["STREAM_DEV"]
STREAM_DEV_WRITE = _P["STREAM_DEV_WRITE"]
VT_NAME_STUB = _P["VT_NAME_STUB"]
VT_BUF_STUB = _P["VT_BUF_STUB"]
CONTAINER_NAME = _P["CONTAINER_NAME"]

# ---------------------------------------------------------------------------------------------
# CRC peripheral
# ---------------------------------------------------------------------------------------------
CRC_DEV_DATA, CRC_DEV_RESULT, CRC_DEV_CTRL = CRC_DEV, CRC_DEV + 0x80, CRC_DEV + 0x84


def on_crc_write(uc, access, address, size, value, user_data):
    """Model the CRC peripheral the firmware's engine talks to.

    0x0100CF78 resets it with `str 1,[0x40105084]`; 0x0100CFBA feeds one u32 per data word to
    0x40105000 (`ldm r1!,{r4}; str r4,[r3]`); 0x0100CFD0 returns `ldr r0,[0x40105080]`.
    Calibrated against the shipped export tr8s_ptn.t8p, whose 0x38/0x3C/entry+0x1C fields the
    firmware wrote with this block: the model is standard CRC-32 (zlib/ISO-HDLC), accumulator
    starting at the empty-CRC state, each written word folded in little-endian order.
    """
    h = user_data
    if h._crc_quiet:
        return True
    if address == CRC_DEV_CTRL:
        h.crc_acc = 0                     # reset: `empty` CRC state
    elif address == CRC_DEV_DATA and size == 4:
        h.crc_acc = zlib.crc32(struct.pack("<I", value & 0xFFFFFFFF), h.crc_acc)
        h.crc_words += 1
    h._crc_quiet = True
    uc.mem_write(CRC_DEV_RESULT, struct.pack("<I", h.crc_acc & 0xFFFFFFFF))
    h._crc_quiet = False
    return True


def stub_sink_write(h):
    """Called as dev->write(sink, offset, size, src) through [sink] +0x10."""
    _sink, offset, size, src = (h.reg(UC_ARM_REG_R0), h.reg(UC_ARM_REG_R1),
                                h.reg(UC_ARM_REG_R2), h.reg(UC_ARM_REG_R3))
    h.sink_calls.append((offset, size, src))
    h.sink_bytes += h.read((src + offset) & 0xFFFFFFFF, size)
    return 0


def stub_container_buf(h):
    """vt[1]: the container's 0x20-byte entry staging slot for `index` (in r1).

    The firmware indexes this array: 0x6000CE14 calls vt[1](container, 0) and CRCs
    `count*0x20` bytes from it, and 0x6000CE9C/0x6000CEFC call vt[1](container, index) to
    reach one entry.  A constant return (the historical m3 stub) would make every section
    share one slot, so the entry-table CRC could not be right.
    """
    index = h.reg(UC_ARM_REG_R1) & 0xFFFFFFFF
    return h.container + 0x14C + 0x20 * index


def stub_dev_write(h):
    """The block/device boundary the firmware's own stream layer calls.

    Called from 0x01009B2A (TCM stream append) as `dev->[0x10](stream, offset, size, src)`
    after 0x01009AE2 has installed `stream+0x28 = stream+0x88+offset`, `+0x2C = capacity-offset`
    and `+0x30 = offset`.  This is the lowest byte-level write the container path performs.

    The record builders pass the *base* of the staging bank as `src` and the record's slot
    offset as `offset` (0x6000FA76: r1 = index_byte * 0x5FB8, r3 = 0x6083E7F4; 0x6000F986:
    r1 = kit_byte * 0x520, r3 = 0x6083E7F4), so the bytes written are `src + offset ...`,
    the same convention the m2 sink device uses.  For index 0 -- the only case m3/m4 drive --
    both conventions coincide, which is why this changes no m3/m4 byte.
    """
    stream, offset, size, src = (h.reg(UC_ARM_REG_R0), h.reg(UC_ARM_REG_R1),
                                 h.reg(UC_ARM_REG_R2), h.reg(UC_ARM_REG_R3))
    h.dev_calls.append((stream, offset, size, src))
    h.dev_bytes += h.read((src + offset) & 0xFFFFFFFF, size)
    return 0


def prepare_sink(h, container):
    """Fabricate the stream object the container expects at container+8.

    Layout derived from the firmware code itself:
      0x01009B2A (through 0x60079CDA) reads [sink+0x25] as an 'active' flag,
      0x01009AE2(seek) fills [sink+0x28]/[sink+0x2C]/[sink+0x30] from [sink+0x74],
      then tail-calls [[sink]+0x10](sink, offset, size, src).
    """
    h.write(SINK, b"\x00" * 0x100)
    h.write(SINK_DEV, b"\x00" * 0x40)
    h.write_u32(SINK, SINK_DEV)              # [sink+0]  = device object
    h.write_u32(SINK_DEV + 0x10, SINK_WRITE_STUB | 1)   # dev->write
    h.write_u32(SINK + 0x74, 0x00100000)     # remaining-space field used by seek
    h.write(SINK + 0x25, b"\x01")           # 'active' byte
    h.write(SINK_WRITE_STUB, b"\x70\x47")  # bx lr (never executed: hook returns first)
    h.write_u32(container + 8, SINK)         # container->sink (PTN append)
    # 0x6000F986 appends its records through the *second* buffer object at container+0x2C
    h.write_u32(container + 0x2C + 8, SINK)


def install(h):
    """Install the CRC register model and the synthesisable device/object stubs."""
    h.uc.hook_add(UC_HOOK_MEM_WRITE, on_crc_write,
                  begin=CRC_DEV, end=CRC_DEV + 0xFFF, user_data=h)   # CRC peripheral register model
    h.install_stub(STREAM_DEV_WRITE, "dev_write", lambda: stub_dev_write(h))
    h.install_stub(VT_NAME_STUB, "container_name", lambda: CONTAINER_NAME)
    h.install_stub(VT_BUF_STUB, "container_buf", lambda: stub_container_buf(h))
    h.install_stub(SINK_WRITE_STUB, "sink-write", lambda: stub_sink_write(h))
