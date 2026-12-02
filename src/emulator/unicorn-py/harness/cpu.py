"""Unicorn wrapper: maps, register seeding, run-until-return, fault reporting."""
from __future__ import annotations

import struct
import sys

try:
    from unicorn import (
        Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
        UC_HOOK_CODE,
        UC_HOOK_MEM_READ_UNMAPPED, UC_HOOK_MEM_WRITE_UNMAPPED, UC_HOOK_MEM_FETCH_UNMAPPED,
        UC_MEM_READ_UNMAPPED, UC_MEM_WRITE_UNMAPPED, UC_MEM_FETCH_UNMAPPED,
    )
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )
except ImportError as exc:  # pragma: no cover - environment guard
    sys.exit(
        "FATAL: the 'unicorn' engine is not importable by %s (%s).\n"
        "Install it in the project venv:\n"
        "  cd tools/emu && python3 -m venv .venv && .venv/bin/pip install unicorn\n"
        "then run this script with tools/emu/.venv/bin/python." % (sys.executable, exc)
    )

from . import memory, trace
from .memory import RET_MAGIC, STACK_TOP

COUNT_LIMIT = 40_000_000           # instruction cap per call (runaway guard)


class CallResult:
    def __init__(self, ok, ret, error=None, pc=None):
        self.ok, self.ret, self.error, self.pc = ok, ret, error, pc

    def __repr__(self):
        if self.ok:
            return f"<returned r0=0x{self.ret:08x}>"
        return f"<failed at pc=0x{(self.pc or 0):08x}: {self.error}>"


class Cpu:
    """One Unicorn instance plus the stub-hook registry and the call/return convention.

    A call writes SP = 0x200FF000, LR = 0x7FFF0001, the arguments into r0..rN, then runs until
    PC reaches 0x7FFF0000.  Anything else (unmapped access, invalid instruction, instruction
    cap) is reported with the faulting PC and LR instead of being guessed at.
    """

    def __init__(self, image, tcm, trap=False):
        self.trap = trap
        self.image = image
        self.tcm = tcm
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        memory.map_image(self.uc, self.image, self.tcm)
        self.stubs = {}              # even address -> (name, fn)
        self.write_traps = []        # (pc, addr, size, value) inside TRACE region
        self.fault = None            # first unmapped access, as a dict
        self._install_mem_hooks()

    # -- setup ------------------------------------------------------------------------------
    def _install_mem_hooks(self):
        uc = self.uc
        if self.trap:      # opt-in: see the unicorn IT-block caveat in docs/emulator-harness.md
            trace.install_write_trap(self)
        for hook in (UC_HOOK_MEM_READ_UNMAPPED, UC_HOOK_MEM_WRITE_UNMAPPED, UC_HOOK_MEM_FETCH_UNMAPPED):
            uc.hook_add(hook, self._on_unmapped)

    def _on_unmapped(self, uc, access, address, size, value, user_data):
        if self.fault is None:
            kind = {UC_MEM_READ_UNMAPPED: "read", UC_MEM_WRITE_UNMAPPED: "write",
                    UC_MEM_FETCH_UNMAPPED: "fetch"}
            self.fault = {
                "access": kind.get(access, str(access)),
                "address": address, "size": size,
                "pc": uc.reg_read(UC_ARM_REG_PC), "lr": uc.reg_read(UC_ARM_REG_LR),
            }
        return False   # stop emulation

    def install_stub(self, addr, name, fn):
        even = addr & ~1
        self.stubs[even] = (name, fn)
        self.uc.hook_add(UC_HOOK_CODE, self._dispatch, begin=even, end=even | 1)

    def _dispatch(self, uc, address, size, user_data):
        name, fn = self.stubs[address & ~1]
        ret = fn()
        uc.reg_write(UC_ARM_REG_R0, ret & 0xFFFFFFFF if ret is not None else 0)
        # return the way `bx lr` would, keeping the Thumb bit: writing an even PC switches
        # unicorn's CPU to ARM state and the next fetch is garbage
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    # -- primitives -------------------------------------------------------------------------
    def reg(self, r):
        return self.uc.reg_read(r)

    def read(self, addr, n):
        return self.uc.mem_read(addr, n)

    def write(self, addr, data):
        self.uc.mem_write(addr, bytes(data))

    def write_u32(self, addr, v):
        self.uc.mem_write(addr, struct.pack("<I", v & 0xFFFFFFFF))

    def read_u32(self, addr):
        return struct.unpack("<I", self.uc.mem_read(addr, 4))[0]

    def read_u8(self, addr):
        return self.uc.mem_read(addr, 1)[0]

    def call(self, addr, args=(), timeout_ms=5000):
        """Call one function with a prepared stack; stop at the fake return address."""
        uc = self.uc
        self.fault = None
        uc.reg_write(UC_ARM_REG_SP, STACK_TOP)
        uc.reg_write(UC_ARM_REG_LR, RET_MAGIC | 1)
        for i, value in enumerate(args):
            uc.reg_write(UC_ARM_REG_R0 + i, value & 0xFFFFFFFF)
        try:
            uc.emu_start(addr | 1, RET_MAGIC, timeout=timeout_ms * 1000, count=COUNT_LIMIT)
        except UcError as exc:
            if self.fault:
                f = self.fault
                return CallResult(False, None,
                                  f"unmapped {f['access']} at 0x{f['address']:08x} "
                                  f"(size {f['size']}, lr=0x{f['lr']:08x})", f["pc"])
            return CallResult(False, None, f"unicorn: {exc}", self.reg(UC_ARM_REG_PC))
        pc = self.reg(UC_ARM_REG_PC)
        if (pc & ~1) == RET_MAGIC:
            return CallResult(True, self.reg(UC_ARM_REG_R0))
        if self.fault:
            f = self.fault
            return CallResult(False, None,
                              f"unmapped {f['access']} at 0x{f['address']:08x} "
                              f"(size {f['size']}, lr=0x{f['lr']:08x})", f["pc"])
        return CallResult(False, None, "did not return (timeout or stray PC)", pc)

    def call_stack(self, addr, args=(), stack_args=(), timeout_ms=5000):
        """Like call(), but places `stack_args` at the callee's incoming [sp], [sp+4], ..."""
        for i, value in enumerate(stack_args):
            self.write_u32(STACK_TOP + 4 * i, value & 0xFFFFFFFF)
        return self.call(addr, args, timeout_ms=timeout_ms)
