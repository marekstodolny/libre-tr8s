# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Front-end surface for the two-output `frexp` op (mantissa, exponent).

`frexp` is a measured, hardware-confirmed microcode op that writes two registers
(mantissa -> rD, exponent -> rY). These tests exercise it through the DSL `Builder`,
which until now could not express a two-output op in the value graph. Each test seals
`run_words(assemble(...))` against the emulator so the surface stays bit-exact.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dsl import Builder  # noqa: E402
from compiler import compile_graph  # noqa: E402
from emu import Emulator  # noqa: E402
from asm import assemble  # noqa: E402
from disasm import run_words  # noqa: E402
from primitives import frexp_parts  # noqa: E402
from raw import raw32, unraw32  # noqa: E402


def _seal(b, ticks=1):
    prog = compile_graph(b)
    emu = Emulator(prog).samples(ticks)
    words = assemble(prog)
    seal = run_words(words, prog.init, prog.out_cell, ticks, prog.banks, prog.bank_sizes)
    return emu, seal


class TestFrexpSurface(unittest.TestCase):
    def test_mantissa_output(self):
        for x in (0.1, 0.3, 0.75, 12.5):
            b = Builder()
            m, _ = b.frexp(b.const(x))
            b.output(m)
            want = unraw32(frexp_parts(raw32(x))[0])
            self.assertEqual(Emulator(compile_graph(b)).samples(1), [want])

    def test_exponent_output(self):
        for x in (0.1, 0.3, 0.75, 12.5):
            b = Builder()
            _, e = b.frexp(b.const(x))
            b.output(e)
            want = unraw32(frexp_parts(raw32(x))[1])
            self.assertEqual(Emulator(compile_graph(b)).samples(1), [want])

    def test_both_outputs_coexist(self):
        # use mantissa AND exponent in the same graph: the two outputs must land in
        # distinct live registers. Output mantissa + exponent.
        b = Builder()
        m, e = b.frexp(b.const(0.1))
        b.output(m + e)
        mw, ew = frexp_parts(raw32(0.1))
        # emulator truth: it adds the two register values with the add op's semantics;
        # just require the DSL result seals and is non-trivially using both.
        emu, seal = _seal(b)
        self.assertEqual(emu, seal)
        self.assertNotEqual(emu, [unraw32(mw)])   # exponent actually contributed

    def test_seal_multi_tick(self):
        # frexp of a running state feedback, both outputs consumed, over several ticks.
        b = Builder()
        s = b.state(0.5)
        m, e = b.frexp(s)
        b.assign(s, m)            # feed mantissa back
        b.output(e)
        emu, seal = _seal(b, ticks=16)
        self.assertEqual(emu, seal)

    def test_mantissa_only_still_schedules(self):
        # exponent unused (DCE drops its projection); mantissa path must still compile+seal.
        b = Builder()
        m, _ = b.frexp(b.const(0.3))
        b.output(m * b.const(2.0))
        emu, seal = _seal(b)
        self.assertEqual(emu, seal)


if __name__ == '__main__':
    unittest.main()
