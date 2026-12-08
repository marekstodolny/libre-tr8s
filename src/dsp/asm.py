# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Assembler: scheduled Program -> 16-bit microcode word stream.

Phase 1 is single-unit-per-packet. Registers are 0..7 (one hex nibble;
store/wrap address them as 8+reg). The stream is padded with 0x0001 NOP
filler to the full install window (no terminator word).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raw import raw32  # noqa: E402

WINDOW_WORDS = 1378
NOP = 0x0001
MAX_REGS = 8


def _wrap_words(dst, src):
    # B.wrap folds one register in place; copy src->dst first if they differ.
    words = []
    if dst != src:
        words += [0x0902, (dst << 12) | 0x0040 | src]   # A.mov.r
    words += [0x0a02, ((8 + dst) << 12) | 0x0ee0 | dst]
    return words


def _tri_words(dst, src):
    # B.tri folds one register in place; copy src->dst first if they differ.
    words = []
    if dst != src:
        words += [0x0902, (dst << 12) | 0x0040 | src]   # A.mov.r
    words += [0x0a02, ((8 + dst) << 12) | 0x0ee0 | (8 | dst)]
    return words


def assemble(program) -> list:
    if program.n_regs > MAX_REGS:
        raise ValueError(f'program needs {program.n_regs} registers; max {MAX_REGS}')
    words = []
    for op in program.ops:
        if op.prim == 'const':
            r = raw32(op.imm)
            words += [0x0904, (op.dst << 12) | 0x0070, (r >> 16) & 0xffff, r & 0xffff]
        elif op.prim == 'load_state':
            words += [0x0c03, (op.dst << 12) | 0x0ff0, 0xa000 | op.cell]
        elif op.prim == 'add':
            x, y = op.src
            words += [0x0902, (op.dst << 12) | 0x0c00 | (x << 6) | y]
        elif op.prim == 'mul':
            x, y = op.src
            words += [0x0902, (op.dst << 12) | 0x0400 | (x << 6) | y]
        elif op.prim == 'tri':
            words += _tri_words(op.dst, op.src[0])
        elif op.prim == 'wrap':
            words += _wrap_words(op.dst, op.src[0])
        elif op.prim == 'store':
            words += [0x0c03, ((8 + op.src[0]) << 12) | 0x0fe0, 0xa000 | op.dst]
        else:
            raise ValueError(f'unsupported op {op.prim!r}')
    if len(words) > WINDOW_WORDS:
        raise ValueError('program exceeds install window')
    return words + [NOP] * (WINDOW_WORDS - len(words))
