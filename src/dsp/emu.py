# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Bit-exact emulator: interprets a scheduled Program over raw 32-bit words.

Registers and memory cells hold RAW words (ints); no float arithmetic occurs
in the interpreter. unraw32 is applied only at the samples() boundary.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from primitives import PRIMS  # noqa: E402
from raw import raw32, unraw32  # noqa: E402


class Emulator:
    def __init__(self, program):
        self.program = program
        self.mem = {w: raw32(v) for w, v in program.init.items()}
        self.regs = [0] * program.n_regs

    def _tick(self) -> int:
        mem, regs = self.mem, self.regs
        for op in self.program.ops:
            if op.prim == 'const':
                regs[op.dst] = raw32(op.imm)
            elif op.prim == 'load_state':
                regs[op.dst] = mem.get(op.cell, 0)
            elif op.prim == 'copy':
                regs[op.dst] = regs[op.src[0]]
            elif op.prim == 'store':
                mem[op.dst] = regs[op.src[0]]
            else:
                regs[op.dst] = PRIMS[op.prim].semantic([regs[s] for s in op.src])
        return mem.get(self.program.out_cell, 0)

    def run(self, ticks: int) -> list:
        return [self._tick() for _ in range(ticks)]

    def samples(self, ticks: int) -> list:
        return [unraw32(w) for w in self.run(ticks)]
