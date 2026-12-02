"""Instruction-hook helpers and logging utilities.

The write trap is opt-in (`--trap`) because of the Unicorn IT-block caveat: see README.md.
"""
from __future__ import annotations

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC

from .memory import TRACE_BASE, TRACE_SIZE


def hexdump(data, base=0, indent="    "):
    data = bytes(data)
    lines = []
    for off in range(0, len(data), 16):
        chunk = data[off:off + 16]
        hexpart = " ".join(f"{b:02x}" for b in chunk).ljust(47)
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{indent}{base + off:08x}  {hexpart}  {text}")
    return "\n".join(lines)


def on_write(uc, access, address, size, value, user_data):
    h = user_data
    if len(h.write_traps) < 4096:
        h.write_traps.append((uc.reg_read(UC_ARM_REG_PC), address, size, value))
    return True


def install_write_trap(h):
    h.uc.hook_add(UC_HOOK_MEM_WRITE, on_write,
                  begin=TRACE_BASE, end=TRACE_BASE + TRACE_SIZE - 1, user_data=h)
