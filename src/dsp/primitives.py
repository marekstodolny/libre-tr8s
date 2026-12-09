# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Primitive library: operations on RAW words, matched against hardware.

Every arithmetic semantic is computed in EXACT integer arithmetic on the RAW
operands and re-encoded by truncation toward zero at the finest exponent that
fits -- the behaviour the hardware multiply was measured to use (see the mul
note). No float arithmetic enters a result; unraw32 is only a convenience for
the ordering primitives (min/max), where float64 orders 29-bit magnitudes
exactly.
"""
from dataclasses import dataclass
from typing import Callable
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raw import raw32, unraw32

_MAG = 1 << 29  # RAW word: sign=bit31, expsel=bits29-30, mag=bits0-28
_SIGN = 1 << 31


@dataclass(frozen=True)
class Primitive:
    name: str
    unit: str
    arity: int
    semantic: Callable[[list[int]], int]


def _parts(w):
    """Decode a RAW word to (sign in {-1,1}, magnitude >= 0, binary shift).

    value = sign * magnitude * 2**shift, with shift = -32 + 4*expsel.
    """
    sign = -1 if (w >> 31) & 1 else 1
    e = (w >> 29) & 3
    return sign, w & (_MAG - 1), (-32 + 4 * e)


def _encode(neg, a, shift):
    """Encode value (-1 if neg) * a * 2**shift into a RAW word, truncating the
    magnitude toward zero at the finest exponent selector that fits."""
    for e in range(4):                       # finest exponent (smallest quantum) first
        d = shift + 32 - 4 * e
        mag = (a << d) if d >= 0 else (a >> (-d))   # >> truncates toward zero
        if mag < _MAG:
            return (_SIGN if (neg and mag != 0) else 0) | (e << 29) | mag
    raise ValueError("result exceeds RAW range")


def _combine(terms):
    """Sum signed terms exactly and encode. Each term is (sign, a, shift) with
    value = sign * a * 2**shift; a >= 0, shift a multiple of 4 down to -32
    (operands) or -64 (products)."""
    fine = min(sh for _, _, sh in terms)
    n = sum(s * a * (1 << (sh - fine)) for s, a, sh in terms)
    return _encode(n < 0, abs(n), fine)


def _term(w):
    s, m, sh = _parts(w)
    return (s, m, sh)


def _neg_term(w):
    s, m, sh = _parts(w)
    return (-s, m, sh)


def _add(words):
    return _combine([_term(words[0]), _term(words[1])])


def _rsub(words):
    # A.rsub = rY - rX ; words = [x, y]
    x, y = words
    return _combine([_term(y), _neg_term(x)])


def _prod_term(wx, wy):
    sx, mx, shx = _parts(wx)
    sy, my, shy = _parts(wy)
    return (sx * sy, mx * my, shx + shy)


def _mul(words):
    # A.mul is bit-exact on silicon (confirmed 35/35): the EXACT integer product
    # of the two RAW operands, magnitude truncated toward zero, finest exponent.
    return _combine([_prod_term(words[0], words[1])])


def _macd(words):
    # A.macD = rX*rY + rD. Fused on silicon (confirmed): exact product plus the
    # accumulator, truncated ONCE -- NOT mul-then-add (that double-truncates).
    x, y, d = words
    return _combine([_prod_term(x, y), _term(d)])


def _cmac(words):
    # M.coeff-MAC = x*y + c*z (a product plus a separately-scaled term). Fused on
    # silicon (confirmed): both exact products are summed and truncated ONCE, not
    # product-by-product. cmac(0.9,0.9,0.1,0.1) -> 0x2d1eb851, one ULP above the
    # product-then-product model 0x2d1eb850.
    x, y, c, z = words
    return _combine([_prod_term(x, y), _prod_term(c, z)])


def _fmad(words):
    # A.fmaD = rX*rD + rY. args = (x, d, y).
    x, d, y = words
    return _combine([_prod_term(x, d), _term(y)])


def _fmsd(words):
    # A.fmsD = -rX*rD + rY. args = (x, d, y).
    x, d, y = words
    s, a, sh = _prod_term(x, d)
    return _combine([(-s, a, sh), _term(y)])


def _sum3(words):
    # A.sum8 = rX + rY + rZ (three-input sum, exact + single truncate).
    return _combine([_term(w) for w in words])


def _select(words):
    # C.cond conditional select, !Z form: (a != b) ? t : f. On silicon the compare
    # subtracts (a - b) and the C word reads the !Z flag (result non-zero); two moves
    # write the destination and the condition suppresses one. Here the test is value
    # inequality (unraw32), which agrees with !Z(a - b): equal values subtract to zero.
    # ASSUMPTION (HW-confirmed only for well-separated operands, facts 3957/3967): the
    # compare does not flush a tiny non-zero difference to zero, so distinct RAW values
    # read as != here. Near-LSB-equal operands are not yet pinned on silicon.
    a, b, t, f = words
    return t if unraw32(a) != unraw32(b) else f


def _wrap(words):
    x = unraw32(words[0])
    return raw32(((x + 1.0) % 2.0) - 1.0)


def _tri(words):
    # Measured on silicon: fold to [-1,1), then a triangle of slope +-2.
    u = unraw32(words[0])
    v = ((u + 1.0) % 2.0) - 1.0
    t = -2.0 * (1.0 + v) if v < -0.5 else (2.0 * v if v < 0.5 else 2.0 * (1.0 - v))
    return raw32(t)


def _min(words):
    a, b = words
    return a if unraw32(a) <= unraw32(b) else b


def _max(words):
    a, b = words
    return a if unraw32(a) >= unraw32(b) else b


def _abs(words):
    # RAW magnitude: clear the sign bit (confirmed on silicon, sel2 0x0ed0).
    return words[0] & 0x7FFFFFFF


def _clamp(words):
    # Hard +-1 saturate (confirmed sel3 0x0ed8). In range the input word is
    # returned bit-for-bit; out of range it snaps to exactly +-1.0.
    w = words[0]
    v = unraw32(w)
    if v > 1.0:
        return raw32(1.0)
    if v < -1.0:
        return raw32(-1.0)
    return w


SHIFT_MODE = {'shl': 1, 'shr': 2, 'shrn': 3}   # B-class SFU selector (isa.json, measured 2026-10-17)


def shift_word(w, mode, y):
    """B-class shift: rD = rX * 2^k, a pure block-float exponent adjust.
    mode 1 (shl) k=+y ; 2 (shr) k=-y ; 3 (shrn) k=-(16+y). Truncates/overflows exactly as the
    other ops (device-confirmed bit-exact on the 3.0e unit, shl/shr/shrn 7/7). y is a 4-bit field."""
    sign, mag, sh = _parts(w)
    k = y if mode == 1 else (-y if mode == 2 else -(16 + y))
    return _encode(sign < 0, mag, sh + k)


def frexp_parts(w):
    """B-class frexp: returns (mantissa_word, exponent_word) with w = mantissa * 2^exponent,
    mantissa in [0.5, 1). Device-confirmed on 3.0e (0.1->(0.8,-3), 0.3->(0.6,-1), 0.75->(0.75,0)).
    This is math.frexp on the decoded value, re-encoded; exponent 0 for a zero input."""
    import math
    m, e = math.frexp(unraw32(w))
    return raw32(m), raw32(float(e))


PRIMS = {
    'add': Primitive('add', 'A', 2, _add),
    'rsub': Primitive('rsub', 'A', 2, _rsub),
    'mul': Primitive('mul', 'A', 2, _mul),
    'macd': Primitive('macd', 'A', 3, _macd),
    'fmad': Primitive('fmad', 'A', 3, _fmad),
    'fmsd': Primitive('fmsd', 'A', 3, _fmsd),
    'sum3': Primitive('sum3', 'A', 3, _sum3),
    'cmac': Primitive('cmac', 'M', 4, _cmac),
    'wrap': Primitive('wrap', 'B', 1, _wrap),
    'tri': Primitive('tri', 'B', 1, _tri),
    'min': Primitive('min', 'B', 2, _min),
    'max': Primitive('max', 'B', 2, _max),
    'abs': Primitive('abs', 'B', 1, _abs),
    'clamp': Primitive('clamp', 'B', 1, _clamp),
    'select': Primitive('select', 'C', 4, _select),
}
