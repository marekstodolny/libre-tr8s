"""Firmware stream-table init and the stream/device objects it builds.

The container is a *stream table*, not a plain buffer.  0x6000812A (the runtime's own system
init, called from 0x600007E8) builds five stream front-ends at 0x6074AF2C + 0x2C*k and five
0x20070-byte stream objects at 0x6079D46C + 0x20070*k (64 KiB data buffer each).
"""
from __future__ import annotations

from harness.devices import STREAM_DEV, STREAM_DEV_WRITE

from fwprofile import module_profile as _profile
_P = _profile("targets.stream_table")

STREAM_TABLE_INIT = _P["STREAM_TABLE_INIT"]
STREAM_OBJ0 = _P["STREAM_OBJ0"]
CONTAINER0 = _P["CONTAINER0"]


def install_stream_table(h):
    """Run the firmware's own system init for the container stream table.

    0x6000812A calls 0x6000A73C(front_end, stream_object, flush_cb) five times; each call
    sets front_end+8 = stream_object, front_end+4/+5 = 0 and creates two kernel objects.
    Three stubs are needed: the two kernel object creators and the post-init publish that
    runs off the end of 0x6000812A (it needs the uT-Kernel object list at 0x010111BC, which
    the kernel's own init fills; the image has zero there).
    """
    before = h.read(CONTAINER0, 0x2C)
    res = h.call(STREAM_TABLE_INIT, (), timeout_ms=20000)
    objs = [h.read_u32(CONTAINER0 + 0x2C * k + 8) for k in range(5)]
    return res, before, objs


def attach_stream_device(h):
    """Hand the firmware's own stream objects a minimum block device.

    The five stream objects (STREAM_OBJ0 + 0x20070*k) are built by 0x01009A61 during
    0x6000812A but their device slot stays 0, because the real device is the file layer.
    0x01009B2A (stream append) needs, from its own code:
        stream+0x00 -> device object
        device+0x10 -> write(stream, offset, size, src)     (tail call at 0x01009B58)
        stream+0x25 -> "open/active" byte                    (read at 0x01009B42)
        stream+0x74 -> capacity, used by the seek at 0x01009AE2
    """
    h.write(STREAM_DEV, b"\x00" * 0x40)
    h.write_u32(STREAM_DEV + 0x10, STREAM_DEV_WRITE | 1)
    h.write(STREAM_DEV_WRITE, b"\x70\x47")          # bx lr; the hook returns first
    for k in range(5):
        st = STREAM_OBJ0 + 0x20070 * k
        h.write_u32(st + 0x00, STREAM_DEV)
        h.write(st + 0x25, b"\x01")
        h.write_u32(st + 0x74, 0x10000)
