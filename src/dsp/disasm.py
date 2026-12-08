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
            d = core >> 12
            x, y = (core >> 6) & 7, core & 15
            if d >= 8:
                # A.sum8 (D>=8): rX + rY + rZ, Z = the op field, writes r(d-8).
                z = (core >> 9) & 7
                ops.append(ScheduledOp("sum3", d - 8, (x, y, z), None))
            else:
                op = (core >> 9) & 7
                # Fused ops read the dst as the accumulator operand (in-place form).
                if op == 0:
                    ops.append(ScheduledOp("copy", d, (core & 15,), None))
                elif op == 2:
                    ops.append(ScheduledOp("mul", d, (x, y), None))
                elif op == 3:
                    ops.append(ScheduledOp("macd", d, (x, y, d), None))   # rX*rY + rD
                elif op == 4:
                    ops.append(ScheduledOp("fmad", d, (x, d, y), None))   # rX*rD + rY
                elif op == 5:
                    ops.append(ScheduledOp("fmsd", d, (x, d, y), None))   # -rX*rD + rY
                elif op == 6:
                    ops.append(ScheduledOp("add", d, (x, y), None))
                elif op == 7:
                    ops.append(ScheduledOp("rsub", d, (x, y), None))
                else:
                    raise ValueError(f"unsupported ALU op {op} in packet 0x{h:04x}")
        elif h == 0x0A02:
            core = words[i + 1]
            op = (core >> 9) & 7
            d = (core >> 12) - 8
            if op == 0:
                ops.append(ScheduledOp("min", d, ((core >> 6) & 7, core & 7), None))
            elif op == 2:
                ops.append(ScheduledOp("max", d, ((core >> 6) & 7, core & 7), None))
            elif op == 7:
                # Unary shape family: selector 2*mY + (Y>>3).
                sel = 2 * ((core >> 4) & 3) + ((core >> 3) & 1)
                name = {4: "wrap", 5: "tri", 2: "abs", 3: "clamp"}.get(sel)
                if name is None:
                    raise ValueError(f"unsupported B-shape selector {sel} in 0x{core:04x}")
                ops.append(ScheduledOp(name, d, (d,), None))
            else:
                raise ValueError(f"unsupported B op {op} in packet 0x{h:04x}")
        elif h == 0x0C03:
            core = words[i + 1]
            k = words[i + 2] & 0x0FFF
            d = core >> 12
            if d >= 8:
                ops.append(ScheduledOp("store", k, (d - 8,), None))
            else:
                ops.append(ScheduledOp("load_state", d, (), None, cell=k))
        elif h == 0x0803:
            # M-class coefficient MAC: x*y + c*z. w1 = D,op1,X,Y ; w2 = Z,op2,C.
            w1, w2 = words[i + 1], words[i + 2]
            d = w1 >> 12
            x, y = (w1 >> 6) & 7, w1 & 15
            z, c = w2 >> 12, (w2 >> 6) & 7
            ops.append(ScheduledOp("cmac", d, (x, y, c, z), None))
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
