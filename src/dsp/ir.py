# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Dataflow IR: a typed value graph built by the user, structure only.

No numeric evaluation happens here. A later scheduler packs the graph into
instruction packets.
"""
from dataclasses import dataclass


@dataclass(eq=False)
class Value:
    op: str            # primitive name, 'const', or 'state'
    args: tuple        # operand Values
    const: float | None


class Graph:
    def __init__(self):
        self.nodes: list[Value] = []
        self.assignments: list[tuple[Value, Value]] = []
        self.out: Value | None = None

    def _node(self, op: str, args: tuple = (), const: float | None = None) -> Value:
        v = Value(op, args, const)
        self.nodes.append(v)
        return v

    def const(self, v: float) -> Value:
        return self._node('const', (), v)

    def add(self, a: Value, b: Value) -> Value:
        return self._node('add', (a, b))

    def wrap(self, a: Value) -> Value:
        return self._node('wrap', (a,))

    def rsub(self, a: Value, b: Value) -> Value:
        """b - a (A.rsub computes rY - rX; here a=X, b=Y)."""
        return self._node('rsub', (a, b))

    def mul(self, a: Value, b: Value) -> Value:
        return self._node('mul', (a, b))

    def macd(self, x: Value, y: Value, d: Value) -> Value:
        """x*y + d, fused (one truncation) -- A.macD."""
        return self._node('macd', (x, y, d))

    def fmad(self, x: Value, d: Value, y: Value) -> Value:
        """x*d + y, fused -- A.fmaD."""
        return self._node('fmad', (x, d, y))

    def fmsd(self, x: Value, d: Value, y: Value) -> Value:
        """-x*d + y, fused -- A.fmsD."""
        return self._node('fmsd', (x, d, y))

    def sum3(self, x: Value, y: Value, z: Value) -> Value:
        """x + y + z (three-input sum) -- A.sum8."""
        return self._node('sum3', (x, y, z))

    def cmac(self, x: Value, y: Value, c: Value, z: Value) -> Value:
        """x*y + c*z, fused (one truncation) -- M-class coefficient multiply-accumulate."""
        return self._node('cmac', (x, y, c, z))

    def tri(self, a: Value) -> Value:
        return self._node('tri', (a,))

    def min(self, a: Value, b: Value) -> Value:
        return self._node('min', (a, b))

    def max(self, a: Value, b: Value) -> Value:
        return self._node('max', (a, b))

    def abs(self, a: Value) -> Value:
        return self._node('abs', (a,))

    def clamp(self, a: Value) -> Value:
        return self._node('clamp', (a,))

    def select(self, a: Value, b: Value, t: Value, f: Value) -> Value:
        """(a != b) ? t : f -- C.cond conditional select (!Z form). Lowers to a
        compare + a predicated two-move packet on hardware."""
        return self._node('select', (a, b, t, f))

    def state(self, init: float) -> Value:
        return self._node('state', (), init)

    def assign(self, s: Value, v: Value) -> None:
        self.assignments.append((s, v))

    def output(self, v: Value) -> None:
        self.out = v
