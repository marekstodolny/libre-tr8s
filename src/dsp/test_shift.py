# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Native B-class shift ops (shl/shr/shrn), confirmed bit-exact on the 3.0e unit."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dsl import Builder  # noqa: E402
from compiler import compile_graph, render  # noqa: E402
from asm import assemble  # noqa: E402
from disasm import run_words  # noqa: E402
from emu import Emulator  # noqa: E402
from raw import raw32, unraw32  # noqa: E402
from primitives import shift_word, SHIFT_MODE  # noqa: E402


class TestShift(unittest.TestCase):
    def test_shl_value(self):
        b = Builder(); b.output(b.shl(b.const(0.1), 2))
        self.assertAlmostEqual(render(b, 1)[0], 0.4, places=5)

    def test_shr_value(self):
        b = Builder(); b.output(b.shr(b.const(0.8), 4))
        self.assertAlmostEqual(render(b, 1)[0], 0.05, places=5)

    def test_shrn_value(self):
        b = Builder(); b.output(b.shrn(b.const(0.5), 0))
        self.assertAlmostEqual(render(b, 1)[0], 0.5 * 2 ** -16, places=8)

    def test_amount_out_of_range_rejected(self):
        b = Builder()
        with self.assertRaises(AssertionError):
            b.shl(b.const(0.1), 16)

    def test_seal_unpacked(self):
        b = Builder(); x = b.state(0.0); b.assign(x, b.wrap(x + b.const(0.05)))
        b.output(b.shl(x, 1) + b.shr(x, 2))
        prog = compile_graph(b)
        self.assertEqual(run_words(assemble(prog), prog.init, prog.out_cell, 20, prog.banks, prog.bank_sizes),
                         Emulator(prog).samples(20))

    def test_seal_packed(self):
        b = Builder(); b.output(b.shl(b.const(0.1), 1) + b.shr(b.const(0.4), 1))
        prog = compile_graph(b)
        self.assertEqual(run_words(assemble(prog, pack=True), prog.init, prog.out_cell, 3,
                                   prog.banks, prog.bank_sizes), Emulator(prog).samples(3))

    def test_const_input_folds(self):
        b = Builder(); b.output(b.shl(b.const(0.1), 2))
        prog = compile_graph(b)
        self.assertFalse(any(o.prim in SHIFT_MODE for o in prog.ops))

    def test_two_shifts_of_one_value_do_not_cse_merge(self):
        b = Builder(); x = b.state(0.0); b.assign(x, b.wrap(x + b.const(0.1)))
        b.output(b.shl(x, 1) + b.shl(x, 3))
        prog = compile_graph(b)
        self.assertEqual(sorted(o.y for o in prog.ops if o.prim == "shl"), [1, 3])

    def test_semantic_matches_device_vectors(self):
        # the 7 vectors confirmed bit-exact on the 3.0e unit
        vecs = [("shl", 1, 0.1, 0.2), ("shl", 2, 0.1, 0.4), ("shl", 3, 0.05, 0.4),
                ("shr", 1, 0.5, 0.25), ("shr", 2, 0.5, 0.125), ("shr", 4, 0.8, 0.05),
                ("shrn", 0, 0.5, 0.5 * 2 ** -16)]
        for op, y, xf, exp in vecs:
            self.assertAlmostEqual(unraw32(shift_word(raw32(xf), SHIFT_MODE[op], y)), exp, places=5)

    def test_disasm_roundtrip(self):
        # a shift packet decodes back to the same op (register in-place form)
        b = Builder(); b.output(b.shr(b.const(0.5) + b.state(0.0), 3))
        prog = compile_graph(b)
        words = assemble(prog)
        self.assertEqual(run_words(words, prog.init, prog.out_cell, 2, prog.banks, prog.bank_sizes),
                         Emulator(prog).samples(2))


class TestFrexp(unittest.TestCase):
    # frexp is a two-output microcode op (mantissa rD, exponent rY), confirmed bit-exact on 3.0e;
    # no DSL surface yet, so it is exercised through hand-built programs (like newton).
    def _prog(self, x, store_reg):
        from schedule import Program, ScheduledOp
        ops = [ScheduledOp('const', 0, (), x),
               ScheduledOp('frexp', 1, (0,), None, y=2),   # r1=mantissa, r2=exponent
               ScheduledOp('store', 0, (store_reg,), None)]
        return Program(ops, {}, 0, 3, {})

    def test_mantissa_value(self):
        self.assertAlmostEqual(Emulator(self._prog(0.1, 1)).samples(1)[0], 0.8, places=5)

    def test_exponent_value(self):
        self.assertAlmostEqual(Emulator(self._prog(0.1, 2)).samples(1)[0], -3.0, places=5)

    def test_seal(self):
        for x, sr in ((0.1, 1), (0.3, 2), (0.75, 1)):
            prog = self._prog(x, sr)
            self.assertEqual(run_words(assemble(prog), prog.init, prog.out_cell, 2,
                                       prog.banks, prog.bank_sizes), Emulator(prog).samples(2))

    def test_device_words(self):
        from primitives import frexp_parts
        # the exact (mantissa, exponent) words read back from the 3.0e unit
        self.assertEqual(frexp_parts(raw32(0.1)), (0x2CCCCCCD, 0xC3000000))
        self.assertEqual(frexp_parts(raw32(0.3)), (0x2999999A, 0xB0000000))
        self.assertEqual(frexp_parts(raw32(0.75)), (0x2C000000, 0x00000000))


if __name__ == "__main__":
    unittest.main()
