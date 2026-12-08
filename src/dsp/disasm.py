# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Independent word-stream decoder for the Phase-1 op set.

Derived from the ISA field layouts only (core word: D=w>>12, op=(w>>9)&7,
X=(w>>6)&7, mY=(w>>4)&3, Y=w&15); deliberately shares nothing with asm.py.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raw import unraw32  # noqa: E402
from schedule import Program, ScheduledOp  # noqa: E402
from emu import Emulator  # noqa: E402


def disassemble(words):
    ops = []
    i = 0
    n = len(words)
    while i < n:
        h = words[i]
        if h < 32:
            i += 1
            continue
        length = h & 0x1F
        if h == 0x0904:
            core = words[i + 1]
            imm = unraw32((words[i + 2] << 16) | words[i + 3])
            ops.append(ScheduledOp("const", core >> 12, (), imm))
        elif h == 0x0902:
            core = words[i + 1]
            op = (core >> 9) & 7
            d = core >> 12
            if op == 0:
                ops.append(ScheduledOp("copy", d, (core & 15,), None))
            elif op == 2:
                ops.append(ScheduledOp("mul", d, ((core >> 6) & 7, core & 15), None))
            elif op == 6:
                ops.append(ScheduledOp("add", d, ((core >> 6) & 7, core & 15), None))
            else:
                raise ValueError(f"unsupported ALU op {op} in packet 0x{h:04x}")
        elif h == 0x0A02:
            core = words[i + 1]
            d = (core >> 12) - 8
            # Y-nibble bit3 distinguishes B.tri (set) from B.wrap (clear).
            name = "tri" if core & 8 else "wrap"
            ops.append(ScheduledOp(name, d, (d,), None))
        elif h == 0x0C03:
            core = words[i + 1]
            k = words[i + 2] & 0x0FFF
            d = core >> 12
            if d >= 8:
                ops.append(ScheduledOp("store", k, (d - 8,), None))
            else:
                ops.append(ScheduledOp("load_state", d, (), None, cell=k))
        else:
            raise ValueError(f"unknown packet header 0x{h:04x}")
        i += length
    return ops


def run_words(words, init, out_cell, ticks):
    ops = disassemble(words)
    # Size the register file from the highest register index used. A store's
    # dst is a MEMORY WORD, not a register, so skip it (but keep its src reg).
    # Seed with -1 so a program with no registers yields n_regs = 0.
    regs = [-1]
    for op in ops:
        if op.prim != "store":
            regs.append(op.dst)
        regs.extend(op.src)
    prog = Program(ops=ops, state_cells={}, out_cell=out_cell,
                   n_regs=max(regs) + 1, init=init)
    return Emulator(prog).samples(ticks)
