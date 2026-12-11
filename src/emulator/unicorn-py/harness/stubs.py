"""Python stubs: file API (open/fread/fwrite/fseek/close), malloc/free, kernel services."""
from __future__ import annotations

import struct

from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
)

from .memory import STACK_TOP, align_up

from fwprofile import module_profile as _profile
_P = _profile("harness.stubs")
SEM_HANDLE = _P["SEM_HANDLE"]

# ---------------------------------------------------------------------------------------------
# File API (addresses)
# ---------------------------------------------------------------------------------------------
OPEN_ADDR = _P["OPEN_ADDR"]
CLOSE_ADDR = _P["CLOSE_ADDR"]
FREAD_ADDR = _P["FREAD_ADDR"]
SEEK_ADDR = _P["SEEK_ADDR"]
FWRITE_ADDR = _P["FWRITE_ADDR"]
HANDLE_GLOBAL = _P["HANDLE_GLOBAL"]
FP_AREA = _P["FP_AREA"]
MALLOC_ADDR = _P["MALLOC_ADDR"]
FREE_ADDR = _P["FREE_ADDR"]

# ---------------------------------------------------------------------------------------------
# Kernel-object services the container stream table's init calls
# ---------------------------------------------------------------------------------------------
RTOS_CREATE_A = _P["RTOS_CREATE_A"]
RTOS_CREATE_B = _P["RTOS_CREATE_B"]
POST_INIT = _P["POST_INIT"]
RTOS_OBJ_A = _P["RTOS_OBJ_A"]
RTOS_OBJ_B = _P["RTOS_OBJ_B"]
RTOS_SEM_CREATE = _P["RTOS_SEM_CREATE"]
RTOS_SEM_WAIT = _P["RTOS_SEM_WAIT"]
RTOS_SEM_SIGNAL = _P["RTOS_SEM_SIGNAL"]


class FileStubs:
    """Python replacements for the firmware file API.  Nothing touches the host filesystem.

    `return_fp` selects the open() convention.  The firmware's open is
    `FILE *open(const char *path, const char *mode)` (0x60057D40: 0x600632BC writes the FILE*
    through an out-parameter and 0x60057D40 returns NULL on failure), so a correct stub must
    return a non-NULL pointer.  The historical m2 behaviour (return 0 and put a handle in
    0x60B0F9E0) is kept for m2 so that milestone stays byte-for-byte reproducible.
    """

    def __init__(self, h):
        self.h = h
        self.next_handle = 0x1000
        self.open_files = {}          # handle -> {"path", "mode"}
        self.captured = bytearray()   # every byte handed to write()
        self.log = []                 # (op, detail)
        self.writes = 0
        self.return_fp = False
        self.fp = FP_AREA
        self.pos = 0                  # current file offset (m4/m5 track seeks; m2/m3 stay at end)
        self.seek_enabled = False     # m4/m5: 0x60057DAA is fseek; m2/m3 keep the historical no-op
        self.loads = 0                # fread calls (m5)

    def cstr(self, addr, limit=256):
        out = bytearray()
        for i in range(limit):
            b = self.h.read(addr + i, 1)[0]
            if b == 0:
                break
            out.append(b)
        return out.decode("latin-1")

    def open(self):
        h = self.h
        path, mode = self.cstr(h.reg(UC_ARM_REG_R0)), self.cstr(h.reg(UC_ARM_REG_R1))
        handle = self.next_handle
        self.next_handle += 1
        self.open_files[handle] = {"path": path, "mode": mode}
        self.pos = 0                                  # a freshly opened file is at offset 0
        if self.return_fp:
            h.write_u32(self.fp, 0)
            self.log.append(("open", f'"{path}" mode="{mode}" -> FILE* 0x{self.fp:08x}'))
            return self.fp
        h.write_u32(HANDLE_GLOBAL, handle)   # legacy device behaviour: handle lands in the global
        self.log.append(("open", f'"{path}" mode="{mode}" -> handle 0x{handle:x}, status 0'))
        return 0                             # legacy stub: 0, which this API reads as NULL

    def write(self):
        h = self.h
        buf, size, count, stream = (h.reg(UC_ARM_REG_R0), h.reg(UC_ARM_REG_R1),
                                    h.reg(UC_ARM_REG_R2), h.reg(UC_ARM_REG_R3))
        n = size * count
        data = h.read(buf, n)
        end = self.pos + n
        if end > len(self.captured):                  # a seek past the end leaves a zero hole
            self.captured.extend(b"\x00" * (end - len(self.captured)))
        self.captured[self.pos:end] = data            # at the end this is exactly `+=`
        self.pos = end
        self.writes += 1
        if self.writes <= 8:
            self.log.append(("write", f"buf=0x{buf:08x} size={size} count={count} "
                                      f"stream=0x{stream:08x} -> {n} bytes"))
        # Model the real device fwrite's register ABI: 0x60057E25 does push {r1,r2,r3,r4,r5,lr}
        # and then reuses its pushed r1/r2/r3 slots as scratch (strd into [sp]/[sp+8]), so its pop
        # returns r1=&acc, r2=1, r3=count. fwrite therefore CLOBBERS r1/r2/r3 and preserves r4-r7.
        # Without this, every Python stub preserves all registers and a dump stub that advances its
        # chunk loop by r2 (which is 1 on real hardware) passes emu but triangular-over-writes on the
        # device (see the dump-all post-mortem). Modeling it makes that whole bug class fail in emu.
        h.uc.reg_write(UC_ARM_REG_R1, STACK_TOP - 0x40)   # &acc, a plausible live stack address
        h.uc.reg_write(UC_ARM_REG_R2, 1)
        h.uc.reg_write(UC_ARM_REG_R3, count & 0xFFFFFFFF)
        return count                          # fwrite returns element count (lands in r0)

    def load_file(self, data):
        """Seed the captured image with bytes the firmware will read back (m5)."""
        self.captured.clear()
        self.captured.extend(data)
        self.pos = 0

    def fread(self):
        """0x60057D94(buf, size, count, FILE*) -- fread.  Serves the captured image (m5)."""
        h = self.h
        buf, size, count, stream = (h.reg(UC_ARM_REG_R0), h.reg(UC_ARM_REG_R1),
                                    h.reg(UC_ARM_REG_R2), h.reg(UC_ARM_REG_R3))
        n = size * count
        chunk = bytes(self.captured[self.pos:self.pos + n])
        if chunk:
            h.write(buf, chunk)
        start = self.pos
        self.pos += len(chunk)
        self.loads += 1
        if self.loads <= 8:
            self.log.append(("fread", f"buf=0x{buf:08x} size={size} count={count} "
                                      f"stream=0x{stream:08x} -> {len(chunk)} bytes @0x{start:x}"))
        return len(chunk) // size if size else 0

    def seek(self):
        """0x60057DAA(FILE*, offset, whence) -- fseek.  Only a real seek when enabled (m4/m5)."""
        h = self.h
        fp, offset, whence = (h.reg(UC_ARM_REG_R0), h.reg(UC_ARM_REG_R1),
                              h.reg(UC_ARM_REG_R2))
        if not self.seek_enabled:
            return 0                          # m2/m3 historical stub: report success, do nothing
        off = struct.unpack("<i", struct.pack("<I", offset & 0xFFFFFFFF))[0]
        base = {0: 0, 1: self.pos, 2: len(self.captured)}.get(whence, 0)
        new = base + off
        if new < 0:
            self.log.append(("seek", f"stream=0x{fp:08x} {off:+d} whence {whence} -> EINVAL"))
            return 0xFFFFFFFF
        self.log.append(("seek", f"stream=0x{fp:08x} {off:+d} whence {whence} -> 0x{new:x}"))
        self.pos = new
        return 0


def stub_malloc(h):
    want = h.reg(UC_ARM_REG_R0)
    size = align_up(max(want, 1), 8)
    p = align_up(h.heap, 8)
    h.heap = p + size
    if h.heap > STACK_TOP:
        raise SystemExit("emulated heap exhausted")
    h.write(p, b"\x00" * size)
    return p


def stub_free(h):
    return 0                                  # bump allocator: free is a no-op


def stub_close(h):
    stream = h.reg(UC_ARM_REG_R0)
    h.files.log.append(("close", f"stream=0x{stream:08x} -> 0"))
    return 0


def install(h, stub_files=True):
    """Install the memory allocator and (optionally) the file-API stubs."""
    h.install_stub(MALLOC_ADDR, "malloc", lambda: stub_malloc(h))
    h.install_stub(FREE_ADDR, "free", lambda: stub_free(h))
    if stub_files:
        h.install_stub(OPEN_ADDR, "open", h.files.open)
        h.install_stub(FREAD_ADDR, "fread", h.files.fread)
        h.install_stub(FWRITE_ADDR, "fwrite", h.files.write)
        h.install_stub(SEEK_ADDR, "fseek", h.files.seek)
        h.install_stub(CLOSE_ADDR, "close", lambda: stub_close(h))


def install_kernel(h):
    """Install the stream table's kernel-object creators and the CRC semaphore services."""
    # milestone 3: the stream table's own object hooks
    h.install_stub(RTOS_CREATE_A, "rtos_create_a", lambda: h.rtos_obj_a)
    h.install_stub(RTOS_CREATE_B, "rtos_create_b", lambda: h.rtos_obj_b)
    h.install_stub(POST_INIT, "post_init", lambda: 0)
    # milestone 4: the uT-Kernel semaphore services the firmware's CRC engine calls.
    # 0x0100CF78 creates (0x01001FBC) and waits on (0x0100213C) a mutex around the CRC
    # peripheral; 0x0100CFAA releases it (0x01002294).  Those need the kernel object tables
    # that the image does not contain, so they are stubbed the same way m3 stubs the stream
    # table's creators.  The CRC maths itself is not stubbed.
    h.install_stub(RTOS_SEM_CREATE, "sem_create", lambda: SEM_HANDLE)
    h.install_stub(RTOS_SEM_WAIT, "sem_wait", lambda: 0)
    h.install_stub(RTOS_SEM_SIGNAL, "sem_signal", lambda: 0)
