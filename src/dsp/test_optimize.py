# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ir import Graph  # noqa: E402
from optimize import optimize  # noqa: E402
from schedule import schedule  # noqa: E402
from emu import Emulator  # noqa: E402
from raw import raw32, unraw32  # noqa: E402
from primitives import PRIMS  # noqa: E402


def n_prim_ops(graph):
    return sum(1 for v in graph.nodes if v.op not in ('const', 'state'))


class TestOptimize(unittest.TestCase):
    def test_cse_merges_identical_subexpr(self):
        # Two structurally identical add(a,b) subexpressions collapse to one node.
        g = Graph()
        a, b = g.const(0.1), g.const(0.2)
        s1 = g.add(a, b)
        s2 = g.add(a, b)        # distinct Value, identical structure
        g.output(g.mul(s1, s2))
        opt = optimize(g)
        # one add survives (the mul reads it twice); const-fold may further reduce,
        # so assert the add count did not duplicate.
        adds = [v for v in opt.nodes if v.op == 'add']
        self.assertLessEqual(len(adds), 1)

    def test_const_fold_add_is_bit_exact(self):
        # add(const,const) folds to a single const equal to the RAW semantic result.
        g = Graph()
        g.output(g.add(g.const(0.1), g.const(0.2)))
        opt = optimize(g)
        self.assertEqual(n_prim_ops(opt), 0)         # the add is gone
        want_word = PRIMS['add'].semantic([raw32(0.1), raw32(0.2)])
        self.assertEqual(raw32(opt.out.const), want_word)   # folded const == exact RAW result

    def test_fold_preserves_emulation_bit_exact(self):
        # The optimized program emulates identically to the naive one, and is no larger.
        g = Graph()
        a, b, c = g.const(0.25), g.const(0.5), g.const(-0.125)
        t = g.mul(g.add(a, b), c)
        g.output(g.add(t, g.mul(a, b)))
        naive = schedule(g)
        opt = schedule(optimize(g))
        self.assertEqual(Emulator(opt).samples(1), Emulator(naive).samples(1))
        self.assertLessEqual(len(opt.ops), len(naive.ops))

    def test_dce_drops_unused_node(self):
        # A node not reachable from the output (or any assignment) is removed.
        g = Graph()
        a, b = g.const(0.3), g.const(0.4)
        _dead = g.mul(a, b)          # never used
        g.output(g.add(a, b))
        opt = optimize(g)
        self.assertNotIn('mul', [v.op for v in opt.nodes])

    def test_state_not_merged_or_folded(self):
        # Two states with the same init stay distinct; a state feeding an op is not folded.
        g = Graph()
        s1, s2 = g.state(0.0), g.state(0.0)
        v = g.add(s1, g.const(0.1))
        g.assign(s1, v)
        g.output(g.add(s2, v))
        opt = optimize(g)
        states = [v for v in opt.nodes if v.op == 'state']
        self.assertEqual(len(states), 2)                 # not merged
        self.assertTrue(any(v.op == 'add' for v in opt.nodes))   # add(state,const) kept

    def test_assignments_preserved_and_remapped(self):
        # Optimization keeps the state-feedback edge and it still emulates.
        g = Graph()
        s = g.state(0.0)
        nxt = g.wrap(g.add(s, g.const(0.25)))
        g.assign(s, nxt)
        g.output(nxt)
        opt_g = optimize(g)
        self.assertEqual(len(opt_g.assignments), 1)
        got = Emulator(schedule(opt_g)).samples(4)
        ref = Emulator(schedule(g)).samples(4)
        self.assertEqual(got, ref)

    def test_fold_skips_when_roundtrip_inexact(self):
        # Guard: if the folded RAW word does not survive re-encoding, the node is NOT folded
        # (seal must stay exact). Use a monkeypatched inexact encoder to force the guard path.
        import optimize as optmod
        g = Graph()
        g.output(g.add(g.const(0.1), g.const(0.2)))
        orig = optmod.raw32
        try:
            optmod.raw32 = lambda x: (orig(x) ^ 1)   # break round-trip deliberately
            opt = optimize(g)
            self.assertEqual(n_prim_ops(opt), 1)     # add NOT folded under broken round-trip
        finally:
            optmod.raw32 = orig

    def test_fold_does_not_raise_on_overflow(self):
        # A const-only op whose RAW result overflows must NOT raise at optimize() time;
        # it stays an op (the naive path defers the overflow to emulation).
        g = Graph()
        g.output(g.mul(g.const(300.0), g.const(300.0)))   # product exceeds RAW range
        opt = optimize(g)                                  # must not raise
        self.assertEqual(n_prim_ops(opt), 1)               # mul kept, not folded

    def test_dead_overflow_node_dropped(self):
        # DCE removes a dead overflowing node; optimize neither raises nor keeps it.
        g = Graph()
        _dead = g.mul(g.const(300.0), g.const(300.0))
        g.output(g.const(0.5))
        opt = optimize(g)
        self.assertNotIn('mul', [v.op for v in opt.nodes])
        self.assertEqual(Emulator(schedule(opt)).samples(1), [0.5])

    def test_unknown_op_does_not_keyerror(self):
        # A node whose op is not a known primitive must not crash the fold path.
        g = Graph()
        bogus = g._node('bogus', (g.const(0.1),))
        g.output(bogus)
        optimize(g)   # must not raise KeyError in the fold branch

    def test_cse_stateful_duplicate_emulates(self):
        # Two identical add(state, const) subexpressions merge and still emulate correctly.
        g = Graph()
        s = g.state(0.0)
        d1 = g.add(s, g.const(0.25))
        d2 = g.add(s, g.const(0.25))
        g.assign(s, d1)
        g.output(g.add(d2, g.const(0.0)))
        opt_g = optimize(g)
        self.assertLessEqual(len([v for v in opt_g.nodes if v.op == 'add']), 2)
        self.assertEqual(Emulator(schedule(opt_g)).samples(4),
                         Emulator(schedule(g)).samples(4))

    def test_fused_fold_matches_emulation(self):
        # Folding a fused macd (x*y+d, one truncation) to a const equals the naive emu.
        g = Graph()
        g.output(g.macd(g.const(0.5), g.const(0.25), g.const(-0.1)))
        self.assertEqual(n_prim_ops(optimize(g)), 0)       # folded away
        self.assertEqual(Emulator(schedule(optimize(g))).samples(1),
                         Emulator(schedule(g)).samples(1))

    def test_idempotent(self):
        # optimize(optimize(g)) == optimize(g) in node count.
        g = Graph()
        a, b = g.const(0.1), g.const(0.2)
        g.output(g.add(g.mul(a, b), g.mul(a, b)))
        one = optimize(g)
        two = optimize(one)
        self.assertEqual(len(two.nodes), len(one.nodes))


if __name__ == '__main__':
    unittest.main()
