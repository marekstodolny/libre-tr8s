# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'voices'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filtered_saw  # noqa: E402
from voices import phasor as ref_phasor  # noqa: E402
from compiler import compile_graph  # noqa: E402


def _avg_abs_step(xs):
    # mean absolute sample-to-sample change -- a proxy for high-frequency content.
    return sum(abs(xs[i + 1] - xs[i]) for i in range(len(xs) - 1)) / max(1, len(xs) - 1)


class TestFilteredSaw(unittest.TestCase):
    def test_runs_stable_in_range(self):
        out = filtered_saw.render(220.0, 1200.0, 2000)
        self.assertEqual(len(out), 2000)
        self.assertTrue(all(-1.0 <= s <= 1.0 for s in out))

    def test_lowpass_smooths_the_saw(self):
        # The filtered saw has less sample-to-sample jump than the raw saw: the
        # low-pass removed high-frequency content.
        raw = ref_phasor.render(ref_phasor.build_phasor(220.0), 2000)
        filt = filtered_saw.render(220.0, 1200.0, 2000)
        self.assertLess(_avg_abs_step(filt[200:]), _avg_abs_step(raw[200:]))

    def test_compiles(self):
        prog = compile_graph(filtered_saw.build(220.0, 1200.0))
        self.assertGreater(len(prog.ops), 0)

    def test_rejects_out_of_band_freq(self):
        with self.assertRaises(ValueError):
            filtered_saw.build(0.0, 1200.0)


if __name__ == '__main__':
    unittest.main()
