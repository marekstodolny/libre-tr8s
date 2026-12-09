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

    def _high_pressure_graph(self, n):
        # right-associative add chain a0+(a1+(...+a_{n-1})): every leaf stays live until the
        # reduction, so n registers are needed at once -- forces spilling under a budget < n.
        from ir import Graph
        g = Graph()
        cs = [g.const(round(0.01 * (i + 1), 2)) for i in range(n)]
        acc = cs[-1]
        for c in reversed(cs[:-1]):
            acc = g.add(c, acc)
        g.output(acc)
        return g

    def test_spill_compiles_and_matches_unspilled(self):
        from emu import Emulator
        from asm import assemble
        from disasm import run_words
        g = self._high_pressure_graph(9)                 # needs 9 live regs
        ref = schedule(g, max_regs=64)                   # room to spare -> n_regs == 9
        self.assertGreaterEqual(ref.n_regs, 9)
        spilled = schedule(g, max_regs=8)                # must fit in 8 via spilling
        self.assertLessEqual(spilled.n_regs, 8)
        # spilling preserves semantics: same samples as the unspilled program
        self.assertEqual(Emulator(spilled).samples(3), Emulator(ref).samples(3))
        # and the assemble->disasm->emu seal still holds for the spilled program
        self.assertEqual(run_words(assemble(spilled), spilled.init, spilled.out_cell, 3),
                         Emulator(spilled).samples(3))
        # it actually spilled: store_state ops for scratch cells beyond the single output cell
        self.assertTrue(any(o.prim == 'store_state' for o in spilled.ops))

    def test_spill_stress_varied_pressure(self):
        from emu import Emulator
        from asm import assemble
        from disasm import run_words
        for n in range(9, 21):
            g = self._high_pressure_graph(n)
            ref = schedule(g, max_regs=64)
            sp = schedule(g, max_regs=8)
            self.assertLessEqual(sp.n_regs, 8, f"n={n}")
            self.assertEqual(Emulator(sp).samples(2), Emulator(ref).samples(2), f"n={n}")
            # both unpacked and packed assembly round-trip through disasm+emu
            for pk in (False, True):
                self.assertEqual(
                    run_words(assemble(sp, pack=pk), sp.init, sp.out_cell, 2),
                    Emulator(sp).samples(2), f"n={n} pack={pk}")

    def test_spill_with_state_feedback(self):
        # high register pressure AND a feedback state cell: the spilled value may be the one
        # fed back, exercising the final ensure() reload before store_state.
        from ir import Graph
        from emu import Emulator
        g = Graph()
        y = g.state(0.0)
        cs = [g.const(round(0.01 * (i + 1), 2)) for i in range(8)]
        acc = y
        for c in reversed(cs):
            acc = g.add(c, acc)          # y live until the very end, plus 8 consts
        g.assign(y, acc)
        g.output(acc)
        ref = schedule(g, max_regs=64)
        sp = schedule(g, max_regs=8)
        self.assertLessEqual(sp.n_regs, 8)
        self.assertEqual(Emulator(sp).samples(4), Emulator(ref).samples(4))

    def test_spill_with_select_caps_budget_to_7(self):
        # select reserves r7 at assemble time; a spilling program that also uses select must stay
        # within 7 registers. schedule caps the budget so assemble never sees r7.
        from ir import Graph
        from asm import assemble
        from disasm import run_words
        from emu import Emulator
        g = Graph()
        cs = [g.const(round(0.01 * (i + 1), 2)) for i in range(9)]
        acc = g.select(cs[0], cs[1], cs[2], cs[3])     # a!=b ? t : f
        for c in reversed(cs[4:]):
            acc = g.add(c, acc)
        g.output(acc)
        sp = schedule(g, max_regs=8)
        self.assertLessEqual(sp.n_regs, 7)
        assemble(sp)                                    # must not raise (no r7 used)
        self.assertEqual(run_words(assemble(sp), sp.init, sp.out_cell, 2), Emulator(sp).samples(2))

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
