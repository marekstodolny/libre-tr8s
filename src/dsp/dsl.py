# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Expression front end: author a voice as ordinary Python arithmetic.

A thin ergonomic layer over the dataflow IR (ir.Graph). `Builder` owns a Graph;
every value it hands back is a `Node` whose operators build IR nodes:

    b = Builder()
    s = b.state(0.0)
    b.assign(s, b.wrap(s + 0.25))     # a ramp phasor
    b.output(b.wrap(s + 0.25))

Operators map to the single-truncation plain ops: `+`->add, `*`->mul, `a - b`->
(b - a) via A.rsub (which computes Y - X), unary `-x`-> 0 - x. Python scalars are
lifted to constants. FUSED ops (macd/fmad/fmsd/sum3/cmac) are deliberately NOT
produced by operator fusion -- they truncate once where `*` then `+` truncates
twice, a different result -- so they stay explicit methods on the Builder.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ir import Graph, Value  # noqa: E402


class Node:
    """A value in a Builder's graph, with arithmetic operators."""
    __slots__ = ('_b', '_v')

    def __init__(self, builder: 'Builder', value: Value):
        self._b = builder
        self._v = value

    # binary arithmetic -------------------------------------------------
    def __add__(self, other):
        return self._b._wrap(self._b.graph.add(self._v, self._b._lift(other)))

    __radd__ = __add__       # add is commutative in operand slotting

    def __mul__(self, other):
        return self._b._wrap(self._b.graph.mul(self._v, self._b._lift(other)))

    __rmul__ = __mul__

    def __sub__(self, other):
        # self - other == other_as_X subtracted from self_as_Y: A.rsub(X, Y) = Y - X.
        return self._b._wrap(self._b.graph.rsub(self._b._lift(other), self._v))

    def __rsub__(self, other):
        # other - self  (other is a scalar on the left): Y=other, X=self.
        return self._b._wrap(self._b.graph.rsub(self._v, self._b._lift(other)))

    def __neg__(self):
        return self._b._wrap(self._b.graph.rsub(self._v, self._b.graph.const(0.0)))


class Builder:
    """Owns an ir.Graph and hands out Node wrappers."""

    def __init__(self):
        self.graph = Graph()

    # leaves ------------------------------------------------------------
    def const(self, x: float) -> Node:
        return self._wrap(self.graph.const(x))

    def state(self, init: float) -> Node:
        return self._wrap(self.graph.state(init))

    def wavetable(self, table, phase: Node) -> Node:
        """Read a preloaded table at a runtime phase in [0, 1): table[floor(phase*len)]."""
        return self._wrap(self.graph.wavetable(table, self._lift(phase)))

    # unary ops ---------------------------------------------------------
    def wrap(self, a: Node) -> Node:
        return self._wrap(self.graph.wrap(self._lift(a)))

    def tri(self, a: Node) -> Node:
        return self._wrap(self.graph.tri(self._lift(a)))

    def shl(self, a: Node, k: int) -> Node:
        """a * 2**k via the native B-class shift (k in 0..15)."""
        return self._wrap(self.graph.shl(self._lift(a), k))

    def shr(self, a: Node, k: int) -> Node:
        """a * 2**-k via the native B-class shift (k in 0..15)."""
        return self._wrap(self.graph.shr(self._lift(a), k))

    def shrn(self, a: Node, k: int) -> Node:
        """a * 2**-(16+k) via the native B-class shift (k in 0..15)."""
        return self._wrap(self.graph.shrn(self._lift(a), k))

    def frexp(self, a: Node) -> tuple:
        """Split `a` into (mantissa, exponent): a = mantissa * 2**exponent, mantissa in [0.5, 1).
        The native two-output op (math.frexp on silicon). Returns two Nodes; use either or both."""
        m, e = self.graph.frexp(self._lift(a))
        return (self._wrap(m), self._wrap(e))

    def abs(self, a: Node) -> Node:
        return self._wrap(self.graph.abs(self._lift(a)))

    def clamp(self, a: Node) -> Node:
        return self._wrap(self.graph.clamp(self._lift(a)))

    # binary ops --------------------------------------------------------
    def rsub(self, a: Node, b: Node) -> Node:
        """b - a (A.rsub computes rY - rX; here a=X, b=Y)."""
        return self._wrap(self.graph.rsub(self._lift(a), self._lift(b)))

    def min(self, a: Node, b: Node) -> Node:
        return self._wrap(self.graph.min(self._lift(a), self._lift(b)))

    def max(self, a: Node, b: Node) -> Node:
        return self._wrap(self.graph.max(self._lift(a), self._lift(b)))

    def select(self, a: Node, b: Node, t: Node, f: Node) -> Node:
        return self._wrap(self.graph.select(
            self._lift(a), self._lift(b), self._lift(t), self._lift(f)))

    # explicit fused ops (single truncation) ----------------------------
    def macd(self, x: Node, y: Node, d: Node) -> Node:
        return self._wrap(self.graph.macd(self._lift(x), self._lift(y), self._lift(d)))

    def fmad(self, x: Node, d: Node, y: Node) -> Node:
        return self._wrap(self.graph.fmad(self._lift(x), self._lift(d), self._lift(y)))

    def fmsd(self, x: Node, d: Node, y: Node) -> Node:
        return self._wrap(self.graph.fmsd(self._lift(x), self._lift(d), self._lift(y)))

    def sum3(self, x: Node, y: Node, z: Node) -> Node:
        return self._wrap(self.graph.sum3(self._lift(x), self._lift(y), self._lift(z)))

    def cmac(self, x: Node, y: Node, c: Node, z: Node) -> Node:
        return self._wrap(self.graph.cmac(
            self._lift(x), self._lift(y), self._lift(c), self._lift(z)))

    # sinks -------------------------------------------------------------
    def assign(self, s: Node, v: Node) -> None:
        self.graph.assign(s._v, self._lift(v))

    def output(self, v: Node) -> None:
        self.graph.output(self._lift(v))

    # helpers -----------------------------------------------------------
    def _wrap(self, value: Value) -> Node:
        return Node(self, value)

    def _lift(self, o) -> Value:
        """Coerce a Node or a Python scalar to an IR Value."""
        if isinstance(o, Node):
            return o._v
        if isinstance(o, bool) or not isinstance(o, (int, float)):
            raise TypeError(f'expected a Node or a real number, got {type(o).__name__}')
        return self.graph.const(float(o))
