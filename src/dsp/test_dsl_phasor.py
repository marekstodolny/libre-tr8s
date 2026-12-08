# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'voices'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dsl_phasor  # noqa: E402
from voices import phasor as ref_phasor  # noqa: E402
from compiler import compile_graph  # noqa: E402
from emu import Emulator  # noqa: E402
from schedule import schedule  # noqa: E402


class TestDslPhasor(unittest.TestCase):
    def test_matches_reference_phasor(self):
        # The DSL-authored, optimizer-compiled phasor emulates identically to the
        # hand-built reference voice (voices/phasor.py).
        got = dsl_phasor.render(440.0, 400)
        ref = Emulator(schedule(ref_phasor.build_phasor(440.0))).samples(400)
        self.assertEqual(got, ref)

    def test_output_in_range(self):
        out = dsl_phasor.render(440.0, 2000)
        self.assertTrue(all(-1.0 <= s < 1.0 for s in out))

    def test_rejects_out_of_band_freq(self):
        for bad in (0.0, -10.0, 60000.0):
            with self.assertRaises(ValueError):
                dsl_phasor.build_phasor(bad)

    def test_compiles_through_optimizer(self):
        # The authored voice compiles (optimize + schedule) without error and yields ops.
        prog = compile_graph(dsl_phasor.build_phasor(440.0))
        self.assertGreater(len(prog.ops), 0)


if __name__ == '__main__':
    unittest.main()
