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


# --- Multi-unit packet packing (opt-in) -----------------------------------
# The single-word A-class ALU ops (add/rsub/mul/sum3) each lower to one 16-bit
# core word inside a header-0x0902 packet. Two such INDEPENDENT ops can ride one
# AA packet (header 0x1503 = (cls 0xa8 'AA')<<5 | len 3; two A-class core words,
# verified against the sister bmc_isa.py decoder). Packing is opt-in and off by
# default: it changes density only, never results, and only for register-
# independent pairs, so the emulator's sequential execution stays bit-identical to
# a parallel commit (no op in the pair reads or overwrites the other's register).
#
# HARDWARE-CONFIRMED (controller live measurement, v3.00): a two-op AA packet
# commits in PARALLEL -- each op reads the PRE-packet register file and the writes
# land after, with no intra-packet forwarding. So for a register-independent pair
# the emulator's sequential tick is bit-identical to silicon. Measured: an add+add
# packet (the second op read the first's OLD destination), and an independent
# mul+mul packet (both products matched their stand-alone values, so two multiplies
# in one packet do not perturb each other through a shared datapath). `_packable_pair`
# reasons about the register file only; that is the sufficient condition confirmed
# here. Packing is still opt-in and the scheduler leaves it off by default (density
# is a later concern); the codec is proven by the seal, the model by hardware.
_A_CORE_OPBITS = {'add': 0x0c00, 'rsub': 0x0e00, 'mul': 0x0400}
AA_HEADER = 0x1503


def _a_core(op):
    """The single A-class core word for a packable op, or None if not packable."""
    if op.prim in _A_CORE_OPBITS:
        x, y = op.src
        return (op.dst << 12) | _A_CORE_OPBITS[op.prim] | (x << 6) | y
    if op.prim == 'sum3':            # rX + rY + rZ, writes r(dst); D>=8 form
        x, y, z = op.src
        return ((8 + op.dst) << 12) | (z << 9) | (x << 6) | y
    return None


def _packable_pair(a, b):
    """True if A-class ops a,b can share one packet: both single-word A-class and
    register-independent (no read-after-write, write-after-write, or write-after-read
    between them), so order of commit cannot matter."""
    if _a_core(a) is None or _a_core(b) is None:
        return False
    return (a.dst != b.dst
            and a.dst not in b.src      # b does not read a's result (RAW)
            and b.dst not in a.src)      # a does not read b's result (WAR)


def _emit_one(op) -> list:
    """Lower a single scheduled op to its own packet's words."""
    if op.prim == 'const':
        r = raw32(op.imm)
        return [0x0904, (op.dst << 12) | 0x0070, (r >> 16) & 0xffff, r & 0xffff]
    if op.prim == 'load_state':
        return [0x0c03, (op.dst << 12) | 0x0ff0, 0xa000 | op.cell]
    if op.prim in _A_CORE_OPBITS or op.prim == 'sum3':   # add/rsub/mul/sum3: one A-class core word
        return [0x0902, _a_core(op)]
    if op.prim == 'macd':             # rX*rY + rD ; args (x, y, d)
        x, y, d = op.src
        return _fuse_words(op.dst, d, 0x0600, x, y)
    if op.prim == 'fmad':             # rX*rD + rY ; args (x, d, y)
        x, d, y = op.src
        return _fuse_words(op.dst, d, 0x0800, x, y)
    if op.prim == 'fmsd':             # -rX*rD + rY ; args (x, d, y)
        x, d, y = op.src
        return _fuse_words(op.dst, d, 0x0a00, x, y)
    if op.prim == 'min':
        x, y = op.src
        return [0x0a02, ((8 + op.dst) << 12) | 0x0000 | (x << 6) | y]
    if op.prim == 'max':
        x, y = op.src
        return [0x0a02, ((8 + op.dst) << 12) | 0x0400 | (x << 6) | y]
    if op.prim == 'wrap':
        return _shape_words(op.dst, op.src[0], 0x0ee0, False)
    if op.prim == 'tri':
        return _shape_words(op.dst, op.src[0], 0x0ee0, True)
    if op.prim == 'abs':
        return _shape_words(op.dst, op.src[0], 0x0ed0, False)
    if op.prim == 'clamp':
        return _shape_words(op.dst, op.src[0], 0x0ed0, True)
    if op.prim == 'cmac':             # M-class x*y + c*z ; args (x, y, c, z) ; writes rD directly
        x, y, c, z = op.src
        w1 = (op.dst << 12) | 0x0800 | (x << 6) | y   # op1=4 (coeff-MAC), mY=0, Y=y
        w2 = (z << 12) | (c << 6)                     # Z=z, op2=0 (register C), C=c
        return [0x0803, w1, w2]
    if op.prim == 'store':
        return [0x0c03, ((8 + op.src[0]) << 12) | 0x0fe0, 0xa000 | op.dst]
    raise ValueError(f'unsupported op {op.prim!r}')


def assemble(program, pack=False) -> list:
    if program.n_regs > MAX_REGS:
        raise ValueError(f'program needs {program.n_regs} registers; max {MAX_REGS}')
    ops = program.ops
    words = []
    i = 0
    while i < len(ops):
        if (pack and i + 1 < len(ops) and _packable_pair(ops[i], ops[i + 1])):
            # Two independent A-class ops share one AA packet.
            words += [AA_HEADER, _a_core(ops[i]), _a_core(ops[i + 1])]
            i += 2
        else:
            words += _emit_one(ops[i])
            i += 1
    if len(words) > WINDOW_WORDS:
        raise ValueError('program exceeds install window')
    return words + [NOP] * (WINDOW_WORDS - len(words))
