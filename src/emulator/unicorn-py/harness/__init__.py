"""Emulation harness for the Roland TR-8S application image.

The image (tr8s_v300.arm.bin) is a bare ARMv7-M Thumb image that the device runs from SDRAM at
0x60000000.  Its reset vector lives in internal boot ROM, so this harness never starts from reset:
it builds the memory map the C runtime would have built (scatter-load image + TCM + zeroed BSS),
sets a stack, and calls one chosen function address at a time.

Verified facts used here (base 0x60000000, file offset = address - 0x60000000):
  * image size 0x26AFC0, SDRAM runs 0x60000000..0x60C00000 (image + BSS + data banks);
  * scatter-load table at 0x600DA068 copies three ranges into TCM at 0x01000000 (70,236 bytes)
    and zeroes 0x6025962C..0x60BFFF28;
  * file API: open 0x60057D40 (status, handle -> 0x60B0F9E0), write 0x60057D94(buf,size,count,
    stream), close 0x60057D04(stream);
  * the byte-copy primitive is memcpy at 0x01006C56, reached through the trampoline 0x60079866.

Dependencies point one way: milestones -> targets -> harness.  This package is the bottom layer;
it never imports a target or a milestone.
"""
from __future__ import annotations

from .cpu import Cpu

from . import devices, memory, stubs, trace


class Harness(Cpu):
    """CPU + the mutable state the stubs and targets share (files, heap, sink, CRC, container)."""

    def __init__(self, image_path, tcm_path=None, trap=False, stub_files=True):
        self.stub_files = stub_files
        self.image_path = image_path
        image = memory.load_image(image_path)
        tcm = memory.load_tcm(image, tcm_path)
        super().__init__(image, tcm, trap=trap)
        self.files = stubs.FileStubs(self)
        self.heap = memory.HEAP_BASE
        self.sink_bytes = bytearray()      # what the synthetic stream object received
        self.sink_calls = []                # (offset, size, src)
        self.container = 0                  # object the container targets operate on (targets set it)
        self.rtos_obj_a = stubs.RTOS_OBJ_A
        self.rtos_obj_b = stubs.RTOS_OBJ_B
        self.dev_bytes = bytearray()       # what the firmware's stream device received
        self.dev_calls = []                # (stream, offset, size, src)
        self.ptn_stream = 0                 # stream object of the PTN front-end (m6) / 0 until init
        self.crc_acc = 0                   # CRC peripheral accumulator (m4)
        self.crc_words = 0                 # u32 words folded in since the last reset
        self._crc_quiet = False
        stubs.install(self, stub_files)
        devices.install(self)
        stubs.install_kernel(self)

    hexdump = staticmethod(trace.hexdump)
