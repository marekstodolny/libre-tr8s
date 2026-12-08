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


def _fuse_words(dst, acc, opbits, x, y):
    # Fused multiply-add (A.macD/fmaD/fmsD): the accumulator operand is read AND
    # written as rD, so copy acc->dst first (the scheduler keeps dst != every src),
    # then the in-place fused packet. opbits selects macD/fmaD/fmsD.
    words = []
    if dst != acc:
        words += [0x0902, (dst << 12) | 0x0040 | acc]   # A.mov.r dst <- acc
    words += [0x0902, (dst << 12) | opbits | (x << 6) | y]
    return words


def _shape_words(dst, src, base, yb3):
    # Unary B-class shape op, folded in place; copy src->dst first if they differ.
    # Selector = 2*mY + yb3 (mY lives in `base`'s bits 5-4); yb3 is Y-nibble bit 3.
    words = []
    if dst != src:
        words += [0x0902, (dst << 12) | 0x0040 | src]   # A.mov.r
    words += [0x0a02, ((8 + dst) << 12) | base | ((8 if yb3 else 0) | dst)]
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
        elif op.prim == 'rsub':
            x, y = op.src
            words += [0x0902, (op.dst << 12) | 0x0e00 | (x << 6) | y]
        elif op.prim == 'mul':
            x, y = op.src
            words += [0x0902, (op.dst << 12) | 0x0400 | (x << 6) | y]
        elif op.prim == 'macd':       # rX*rY + rD ; args (x, y, d)
            x, y, d = op.src
            words += _fuse_words(op.dst, d, 0x0600, x, y)
        elif op.prim == 'fmad':       # rX*rD + rY ; args (x, d, y)
            x, d, y = op.src
            words += _fuse_words(op.dst, d, 0x0800, x, y)
        elif op.prim == 'fmsd':       # -rX*rD + rY ; args (x, d, y)
            x, d, y = op.src
            words += _fuse_words(op.dst, d, 0x0a00, x, y)
        elif op.prim == 'sum3':       # rX + rY + rZ ; writes r(dst)
            x, y, z = op.src
            words += [0x0902, ((8 + op.dst) << 12) | (z << 9) | (x << 6) | y]
        elif op.prim == 'min':
            x, y = op.src
            words += [0x0a02, ((8 + op.dst) << 12) | 0x0000 | (x << 6) | y]
        elif op.prim == 'max':
            x, y = op.src
            words += [0x0a02, ((8 + op.dst) << 12) | 0x0400 | (x << 6) | y]
        elif op.prim == 'wrap':
            words += _shape_words(op.dst, op.src[0], 0x0ee0, False)
        elif op.prim == 'tri':
            words += _shape_words(op.dst, op.src[0], 0x0ee0, True)
        elif op.prim == 'abs':
            words += _shape_words(op.dst, op.src[0], 0x0ed0, False)
        elif op.prim == 'clamp':
            words += _shape_words(op.dst, op.src[0], 0x0ed0, True)
        elif op.prim == 'cmac':       # M-class x*y + c*z ; args (x, y, c, z) ; writes rD directly
            x, y, c, z = op.src
            w1 = (op.dst << 12) | 0x0800 | (x << 6) | y   # op1=4 (coeff-MAC), mY=0, Y=y
            w2 = (z << 12) | (c << 6)                     # Z=z, op2=0 (register C), C=c
            words += [0x0803, w1, w2]
        elif op.prim == 'store':
            words += [0x0c03, ((8 + op.src[0]) << 12) | 0x0fe0, 0xa000 | op.dst]
        else:
            raise ValueError(f'unsupported op {op.prim!r}')
    if len(words) > WINDOW_WORDS:
        raise ValueError('program exceeds install window')
    return words + [NOP] * (WINDOW_WORDS - len(words))
