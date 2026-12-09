# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schedule import schedule  # noqa: E402
from test_util import build_test_phasor_graph  # noqa: E402


class TestSchedule(unittest.TestCase):
    def test_phasor_schedule_invariants(self):
        prog = schedule(build_test_phasor_graph())
        kinds = [o.prim for o in prog.ops]
        self.assertEqual(kinds.count('add'), 1)
        self.assertEqual(kinds.count('wrap'), 1)
        self.assertTrue(any(o.imm == 0.25 for o in prog.ops))
        self.assertEqual(len(prog.state_cells), 1)
        written = set()
        for o in prog.ops:
            for s in o.src:
                self.assertIn(s, written)
            written.add(o.dst)

    def test_state_init_and_cells(self):
        prog = schedule(build_test_phasor_graph())
        (cell,) = prog.state_cells.values()
        self.assertEqual(prog.init[cell], 0.0)
        self.assertNotEqual(cell, prog.out_cell)
        # state feedback cell is written via store_state (0x0ff0 port); the output via store (0x0fe0)
        state_stores = [o for o in prog.ops if o.prim == 'store_state']
        out_stores = [o for o in prog.ops if o.prim == 'store']
        self.assertEqual({o.dst for o in state_stores}, {cell})
        self.assertEqual({o.dst for o in out_stores}, {prog.out_cell})

    def test_register_reuse(self):
        from ir import Graph
        g = Graph()
        x = g.const(0.1)
        for _ in range(6):
            x = g.add(x, g.const(0.1))
        g.output(x)
        prog = schedule(g)
        self.assertLess(prog.n_regs, 8)
        live = set()
        for o in prog.ops:  # no op may read a register before it is written
            for s in o.src:
                self.assertIn(s, live)
            if o.prim not in ('store', 'store_state'):
                live.add(o.dst)


if __name__ == '__main__':
    unittest.main()
