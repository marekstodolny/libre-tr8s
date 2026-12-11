# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compiler import compile_graph  # noqa: E402
from disasm import run_words  # noqa: E402
from dsl import Builder  # noqa: E402
from emu import Emulator  # noqa: E402
from asm import assemble  # noqa: E402
from raw import raw32, unraw32  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'voices'))
import wavetable as wt_voice  # noqa: E402


TABLE = [-1.0, -0.5, 0.0, 0.25, 0.5, 0.75, 0.875, 0.9375]


class TestWavetable(unittest.TestCase):
    def test_wavetable_read_indexes_table(self):
        # a static phase of 0.5 reads table[floor(0.5*8)] = table[4] = 0.5
        b = Builder()
        b.output(b.wavetable(TABLE, b.const(0.5)))
        self.assertEqual(Emulator(compile_graph(b)).samples(1), [0.5])

    def test_wavetable_each_slot_reachable(self):
        # a phase at each slot center returns that slot's value (true indexing through the DSL).
        for i, val in enumerate(TABLE):
            b = Builder()
            b.output(b.wavetable(TABLE, b.const((i + 0.25) / len(TABLE))))
            self.assertEqual(Emulator(compile_graph(b)).samples(1), [val])

    def test_wavetable_voice_seal(self):
        # the whole voice seals bit-exact: run_words(assemble) == Emulator, and every output is
        # a table value (the oscillator only ever reads the table).
        b = wt_voice.build(1500.0, TABLE)
        prog = compile_graph(b)
        emu = Emulator(prog).samples(64)
        words = assemble(prog)
        seal = run_words(words, prog.init, prog.out_cell, 64, prog.banks, prog.bank_sizes)
        self.assertEqual(emu, seal)
        tbl_vals = {unraw32(raw32(v)) for v in TABLE}
        self.assertTrue(set(emu).issubset(tbl_vals), f'off-table samples: {set(emu) - tbl_vals}')

    def test_wavetable_voice_seal_packed(self):
        # the packer must not break the indexed-memory path.
        b = wt_voice.build(1500.0, TABLE)
        prog = compile_graph(b)
        emu = Emulator(prog).samples(64)
        packed = assemble(prog, pack=True)
        seal = run_words(packed, prog.init, prog.out_cell, 64, prog.banks, prog.bank_sizes)
        self.assertEqual(emu, seal)

    def test_two_wavetables_in_one_program(self):
        # Two wavetables now co-exist in one program: both share bank0 at distinct base offsets,
        # the base folded into each read's index. Each reads its own table independently.
        t0 = [0.1, 0.2, 0.3, 0.4]
        t1 = [-0.5, -0.25, 0.25, 0.5, 0.75, 0.875]
        b = Builder()
        a = b.wavetable(t0, b.const(0.5))     # t0[floor(0.5*4)] = t0[2] = 0.3
        c = b.wavetable(t1, b.const(0.5))     # t1[floor(0.5*6)] = t1[3] = 0.5
        b.output(a + c)
        self.assertAlmostEqual(Emulator(compile_graph(b)).samples(1)[0], 0.3 + 0.5, places=5)

    def test_two_wavetables_each_slot_reachable(self):
        # every slot of both tables is addressable after concatenation into bank0.
        # (exact binary fractions so the raw32 round-trip compares equal)
        t0 = [0.125, 0.25, 0.375, 0.5]
        t1 = [-0.5, -0.25, 0.25, 0.5, 0.75, 0.875]
        for i, v0 in enumerate(t0):
            b = Builder()
            r0 = b.wavetable(t0, b.const((i + 0.25) / len(t0)))
            _ = b.wavetable(t1, b.const(0.0))   # second table present (forces base offset on it)
            b.output(r0)
            self.assertEqual(Emulator(compile_graph(b)).samples(1), [v0])
        for j, v1 in enumerate(t1):
            b = Builder()
            _ = b.wavetable(t0, b.const(0.0))
            r1 = b.wavetable(t1, b.const((j + 0.25) / len(t1)))
            b.output(r1)
            self.assertEqual(Emulator(compile_graph(b)).samples(1), [v1])

    def test_two_wavetables_seal_packed(self):
        t0 = [0.1, 0.2, 0.3, 0.4]
        t1 = [-0.5, -0.25, 0.25, 0.5]
        b = Builder()
        ph = b.state(0.0)
        b.assign(ph, b.wrap(ph + b.const(0.01)))
        b.output(b.wavetable(t0, ph) + b.wavetable(t1, ph))
        prog = compile_graph(b)
        emu = Emulator(prog).samples(32)
        for words in (assemble(prog), assemble(prog, pack=True)):
            seal = run_words(words, prog.init, prog.out_cell, 32, prog.banks, prog.bank_sizes)
            self.assertEqual(emu, seal)


if __name__ == '__main__':
    unittest.main()
