# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Primitive library: operations on RAW words, matched against hardware.

Every semantic decodes its RAW inputs, computes in float, and re-encodes.
"""
from dataclasses import dataclass
from typing import Callable
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raw import raw32, unraw32


@dataclass(frozen=True)
class Primitive:
    name: str
    unit: str
    arity: int
    semantic: Callable[[list[int]], int]


def _add(words):
    x, y = (unraw32(w) for w in words)
    return raw32(x + y)


def _wrap(words):
    x = unraw32(words[0])
    return raw32(((x + 1.0) % 2.0) - 1.0)


_MAG = 1 << 29  # RAW word: sign=bit31, expsel=bits29-30, mag=bits0-28


def _decode(w):
    return (-1 if (w >> 31) & 1 else 1), (w >> 29) & 3, w & (_MAG - 1)


def _mul(words):
    # A.mul is bit-exact on silicon (confirmed 35/35) as the EXACT integer product of the two
    # RAW operands, magnitude TRUNCATED toward zero, at the finest exponent selector that fits.
    # value = (-1)^sign * mag * 2^(-32 + 4*expsel). A float multiply + nearest-round is 1 ULP high.
    wx, wy = words
    sx, ex, mx = _decode(wx)
    sy, ey, my = _decode(wy)
    num = sx * mx * sy * my                      # exact signed integer product
    shift = (-32 + 4 * ex) + (-32 + 4 * ey)
    neg = num < 0
    a = -num if neg else num
    for e in range(4):                           # finest exponent (smallest quantum) first
        d = shift - (-32 + 4 * e)
        mag = (a << d) if d >= 0 else (a >> (-d))   # >> truncates toward zero
        if mag < _MAG:
            return (int(neg and mag != 0) << 31) | (e << 29) | mag
    raise ValueError("mul result exceeds RAW range")


def _tri(words):
    # Measured on silicon: fold to [-1,1), then a triangle of slope +-2.
    u = unraw32(words[0])
    v = ((u + 1.0) % 2.0) - 1.0
    t = -2.0 * (1.0 + v) if v < -0.5 else (2.0 * v if v < 0.5 else 2.0 * (1.0 - v))
    return raw32(t)


PRIMS = {
    'add': Primitive('add', 'A', 2, _add),
    'wrap': Primitive('wrap', 'B', 1, _wrap),
    'mul': Primitive('mul', 'A', 2, _mul),
    'tri': Primitive('tri', 'B', 1, _tri),
}
