# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dsl import Builder  # noqa: E402
from ir import Graph  # noqa: E402
from schedule import schedule  # noqa: E402
from emu import Emulator  # noqa: E402


def emu_eq(prog_a, prog_b, n=4):
    return Emulator(prog_a).samples(n) == Emulator(prog_b).samples(n)


class TestDsl(unittest.TestCase):
    def test_add_and_mul_operators(self):
        b = Builder()
        x, y = b.const(0.25), b.const(0.5)
        b.output(x * y + x)
        # Hand-built equivalent: add(mul(x,y), x)
        g = Graph()
        cx, cy = g.const(0.25), g.const(0.5)
        g.output(g.add(g.mul(cx, cy), cx))
        self.assertTrue(emu_eq(schedule(b.graph), schedule(g), 1))

    def test_scalar_lifts_to_const(self):
        # A bare Python float on either side of an operator becomes a const.
        b = Builder()
        x = b.const(0.1)
        b.output(x + 0.2)
        self.assertEqual(Emulator(schedule(b.graph)).samples(1),
                         Emulator(schedule(_add_consts(0.1, 0.2))).samples(1))
        b2 = Builder()
        b2.output(0.2 + b2.const(0.1))     # __radd__
        self.assertEqual(Emulator(schedule(b2.graph)).samples(1),
                         Emulator(schedule(_add_consts(0.1, 0.2))).samples(1))

    def test_subtraction_direction(self):
        # a - b must compute a minus b (lowered via rsub, which is Y - X).
        b = Builder()
        b.output(b.const(0.75) - b.const(0.25))
        got = Emulator(schedule(b.graph)).samples(1)[0]
        self.assertAlmostEqual(got, 0.5, places=5)

    def test_rsub_scalar_left(self):
        # 1.0 - x  (reflected subtraction) computes 1 minus x.
        b = Builder()
        b.output(1.0 - b.const(0.25))
        self.assertAlmostEqual(Emulator(schedule(b.graph)).samples(1)[0], 0.75, places=5)

    def test_negation(self):
        b = Builder()
        b.output(-b.const(0.25))
        self.assertAlmostEqual(Emulator(schedule(b.graph)).samples(1)[0], -0.25, places=5)

    def test_unary_and_binary_helpers(self):
        b = Builder()
        x, y = b.const(-0.3), b.const(0.4)
        b.output(b.max(b.abs(x), y))
        self.assertAlmostEqual(Emulator(schedule(b.graph)).samples(1)[0], 0.4, places=5)

    def test_explicit_fused_macd(self):
        # Fused ops stay explicit (one truncation) and are NOT produced by * then +.
        b = Builder()
        x, y, d = b.const(0.5), b.const(0.25), b.const(-0.1)
        b.output(b.macd(x, y, d))
        g = Graph()
        g.output(g.macd(g.const(0.5), g.const(0.25), g.const(-0.1)))
        self.assertTrue(emu_eq(schedule(b.graph), schedule(g), 1))

    def test_star_plus_is_not_macd(self):
        # x*y + d via operators lowers to mul + add (two truncations), NOT macd.
        b = Builder()
        x, y, d = b.const(0.5), b.const(0.25), b.const(-0.1)
        b.output(x * y + d)
        prims = [v.op for v in b.graph.nodes]
        self.assertIn('mul', prims)
        self.assertIn('add', prims)
        self.assertNotIn('macd', prims)

    def test_state_feedback_phasor(self):
        # A ramp phasor authored in the DSL emulates like the hand-built one.
        b = Builder()
        s = b.state(0.0)
        nxt = b.wrap(s + 0.25)
        b.assign(s, nxt)
        b.output(nxt)
        g = Graph()
        gs = g.state(0.0)
        gn = g.wrap(g.add(gs, g.const(0.25)))
        g.assign(gs, gn)
        g.output(gn)
        self.assertTrue(emu_eq(schedule(b.graph), schedule(g), 6))


def _add_consts(a, c):
    g = Graph()
    g.output(g.add(g.const(a), g.const(c)))
    return g


if __name__ == '__main__':
    unittest.main()
