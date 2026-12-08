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


def _mul(words):
    x, y = (unraw32(w) for w in words)
    return raw32(x * y)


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
