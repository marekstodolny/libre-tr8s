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

    def mul(self, a: Value, b: Value) -> Value:
        return self._node('mul', (a, b))

    def tri(self, a: Value) -> Value:
        return self._node('tri', (a,))

    def state(self, init: float) -> Value:
        return self._node('state', (), init)

    def assign(self, s: Value, v: Value) -> None:
        self.assignments.append((s, v))

    def output(self, v: Value) -> None:
        self.out = v
