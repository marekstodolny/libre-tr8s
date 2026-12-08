# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib  # noqa: E402
from dsl import Builder  # noqa: E402
from compiler import render  # noqa: E402

TOL = 1e-3   # RAW truncation tolerance


class TestLib(unittest.TestCase):
    def test_delay1(self):
        b = Builder()
        out = lib.delay1(b, b.const(0.5))
        b.output(out)
        self.assertEqual(render(b, 4), [0.0, 0.5, 0.5, 0.5])

    def test_delay1_init(self):
        b = Builder()
        b.output(lib.delay1(b, b.const(0.25), init=-0.5))
        self.assertAlmostEqual(render(b, 1)[0], -0.5, places=5)

    def test_one_pole_lp_step_converges(self):
        # Step input 0.5: the LP output rises monotonically toward 0.5.
        b = Builder()
        b.output(lib.one_pole_lp(b, b.const(0.5), 0.2))
        out = render(b, 200)
        self.assertTrue(all(out[i] <= out[i + 1] + TOL for i in range(len(out) - 1)))
        self.assertAlmostEqual(out[-1], 0.5, delta=1e-2)

    def test_one_pole_lp_k1_passthrough(self):
        # k=1 passes the input straight through (y = y_prev + 1*(x - y_prev) = x).
        b = Builder()
        b.output(lib.one_pole_lp(b, b.const(0.3), 1.0))
        out = render(b, 5)
        self.assertTrue(all(abs(s - 0.3) < TOL for s in out))

    def test_one_pole_lp_rejects_bad_k(self):
        for bad in (0.0, -0.1, 1.5):
            with self.assertRaises(ValueError):
                lib.one_pole_lp(Builder(), Builder().const(0.0), bad)

    def test_one_pole_hp_blocks_dc(self):
        # High-pass of a constant decays toward 0.
        b = Builder()
        b.output(lib.one_pole_hp(b, b.const(0.5), 0.3))
        out = render(b, 300)
        self.assertLess(abs(out[-1]), 1e-2)

    def test_dc_block_removes_constant(self):
        b = Builder()
        b.output(lib.dc_block(b, b.const(0.4)))
        out = render(b, 1000)
        self.assertLess(abs(out[-1]), 2e-2)      # steady DC is driven out

    def test_dc_block_rejects_bad_r(self):
        for bad in (0.0, 1.0, 1.5):
            with self.assertRaises(ValueError):
                lib.dc_block(Builder(), Builder().const(0.0), bad)

    def test_fir_moving_average(self):
        # A 2-tap [0.5, 0.5] averager on a step 0.0->0.5: first out 0.25, then 0.5.
        b = Builder()
        b.output(lib.fir(b, b.const(0.5), [0.5, 0.5]))
        out = render(b, 3)
        self.assertAlmostEqual(out[0], 0.25, delta=TOL)   # (0.5*0.5 + 0.0*0.5)
        self.assertAlmostEqual(out[1], 0.5, delta=TOL)    # (0.5*0.5 + 0.5*0.5)

    def test_fir_single_tap_is_gain(self):
        b = Builder()
        b.output(lib.fir(b, b.const(0.4), [0.5]))
        self.assertAlmostEqual(render(b, 1)[0], 0.2, delta=TOL)

    def test_fir_empty_rejected(self):
        with self.assertRaises(ValueError):
            lib.fir(Builder(), Builder().const(0.0), [])

    def test_blocks_compose(self):
        # dc_block -> one_pole_lp chains and renders in range.
        b = Builder()
        x = b.const(0.6)
        y = lib.one_pole_lp(b, lib.dc_block(b, x), 0.25)
        b.output(y)
        out = render(b, 100)
        self.assertEqual(len(out), 100)
        self.assertTrue(all(-1.0 <= s < 1.0 for s in out))


if __name__ == '__main__':
    unittest.main()
