# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compiler import compile_graph, render  # noqa: E402
from dsl import Builder  # noqa: E402
from ir import Graph  # noqa: E402
from optimize import optimize  # noqa: E402
from schedule import schedule  # noqa: E402
from emu import Emulator  # noqa: E402


class TestCompiler(unittest.TestCase):
    def test_accepts_builder_and_graph(self):
        b = Builder()
        b.output(b.const(0.1) + b.const(0.2))
        from_builder = compile_graph(b)
        from_graph = compile_graph(b.graph)
        self.assertEqual(Emulator(from_builder).samples(1), Emulator(from_graph).samples(1))

    def test_equals_optimize_then_schedule(self):
        g = Graph()
        g.output(g.add(g.mul(g.const(0.25), g.const(0.5)), g.const(0.1)))
        prog = compile_graph(g)
        ref = schedule(optimize(g))
        self.assertEqual(Emulator(prog).samples(1), Emulator(ref).samples(1))
        self.assertEqual(len(prog.ops), len(ref.ops))

    def test_optimizing_path_is_no_larger_than_naive(self):
        # The compiled (optimized) program is bit-exact to and no larger than the naive schedule.
        g = Graph()
        a, b = g.const(0.25), g.const(0.5)
        g.output(g.add(g.mul(a, b), g.mul(a, b)))     # shared subexpr + const-foldable
        naive = schedule(g)
        comp = compile_graph(g)
        self.assertEqual(Emulator(comp).samples(1), Emulator(naive).samples(1))
        self.assertLessEqual(len(comp.ops), len(naive.ops))

    def test_render_compiles_and_emulates(self):
        b = Builder()
        s = b.state(0.0)
        nxt = b.wrap(s + 0.25)
        b.assign(s, nxt)
        b.output(nxt)
        got = render(b, 6)
        # ramp 0.25,0.5,0.75,wrap... matches the hand-built phasor through the same path
        ref = Emulator(compile_graph(b)).samples(6)
        self.assertEqual(got, ref)
        self.assertEqual(len(got), 6)

    def test_rejects_bad_source(self):
        with self.assertRaises(TypeError):
            compile_graph(42)

    def test_compile_words_seal(self):
        # Packed microcode, disassembled and emulated, equals the emulated Program.
        from compiler import compile_words  # noqa: E402
        from disasm import run_words  # noqa: E402
        g = Graph()
        a, b, c, d = g.const(0.1), g.const(0.2), g.const(0.3), g.const(0.4)
        g.output(g.add(g.mul(a, b), g.mul(c, d)))     # two independent muls + an add
        prog = compile_graph(g)
        words = compile_words(g, pack=True)
        self.assertEqual(run_words(words, prog.init, prog.out_cell, 1),
                         Emulator(prog).samples(1))

    def test_compile_words_pack_is_no_longer(self):
        # Packing never makes the program longer than the unpacked form.
        from compiler import compile_words  # noqa: E402
        g = Graph()
        a, b, c, d = g.const(0.1), g.const(0.2), g.const(0.3), g.const(0.4)
        g.output(g.add(g.mul(a, b), g.mul(c, d)))
        packed = [w for w in compile_words(g, pack=True) if w != 0x0001]
        plain = [w for w in compile_words(g, pack=False) if w != 0x0001]
        self.assertLessEqual(len(packed), len(plain))


if __name__ == '__main__':
    unittest.main()
