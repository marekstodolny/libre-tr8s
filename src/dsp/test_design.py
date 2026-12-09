# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import design  # noqa: E402
import lib  # noqa: E402
from dsl import Builder  # noqa: E402
from compiler import render  # noqa: E402

FS = 96000.0


def dc_gain(c):
    b0, b1, b2, a1, a2 = c
    return (b0 + b1 + b2) / (1.0 + a1 + a2)


def nyquist_gain(c):
    # z = -1: (b0 - b1 + b2) / (1 - a1 + a2)
    b0, b1, b2, a1, a2 = c
    return (b0 - b1 + b2) / (1.0 - a1 + a2)


class TestDesign(unittest.TestCase):
    def test_lowpass_dc_gain_unity(self):
        c = design.lowpass(1000.0, FS)
        self.assertAlmostEqual(dc_gain(c), 1.0, places=6)
        self.assertAlmostEqual(nyquist_gain(c), 0.0, places=6)
        self.assertTrue(design.is_stable(c))

    def test_highpass_gains(self):
        c = design.highpass(1000.0, FS)
        self.assertAlmostEqual(dc_gain(c), 0.0, places=6)
        self.assertAlmostEqual(nyquist_gain(c), 1.0, places=6)
        self.assertTrue(design.is_stable(c))

    def test_bandpass_dc_and_nyquist_zero(self):
        c = design.bandpass(1000.0, FS)
        self.assertAlmostEqual(dc_gain(c), 0.0, places=6)
        self.assertAlmostEqual(nyquist_gain(c), 0.0, places=6)
        self.assertTrue(design.is_stable(c))

    def test_stability_across_cutoffs_and_q(self):
        for fc in (50.0, 1000.0, 20000.0, 40000.0):
            for q in (0.5, 0.7071, 2.0, 8.0):
                for fn in (design.lowpass, design.highpass, design.bandpass):
                    self.assertTrue(design.is_stable(fn(fc, FS, q)),
                                    msg=f"{fn.__name__} fc={fc} q={q} unstable")

    def test_rejects_out_of_band(self):
        for fc in (0.0, -1.0, FS / 2, FS):
            with self.assertRaises(ValueError):
                design.lowpass(fc, FS)
        with self.assertRaises(ValueError):
            design.lowpass(1000.0, FS, q=0.0)
        with self.assertRaises(ValueError):
            design.lowpass(1000.0, 0.0)

    def test_designed_lowpass_runs_stable_in_emulator(self):
        # A designed Butterworth LP, fed a small step, stays bounded and settles near DC gain 1.
        c = design.lowpass(2000.0, FS)
        b = Builder()
        b.output(lib.biquad(b, b.const(0.05), *c))
        out = render(b, 500)
        self.assertTrue(all(abs(s) < 1.0 for s in out))
        self.assertAlmostEqual(out[-1], 0.05, delta=5e-3)

    def test_lowpass_attenuates_high_more_than_low(self):
        # Magnitude response |H(e^jw)| at a low freq > at a high freq for a lowpass.
        c = design.lowpass(2000.0, FS)

        def mag(c, f):
            b0, b1, b2, a1, a2 = c
            w = 2 * math.pi * f / FS
            num = complex(b0) + b1 * complex(math.cos(-w), math.sin(-w)) + \
                b2 * complex(math.cos(-2 * w), math.sin(-2 * w))
            den = complex(1.0) + a1 * complex(math.cos(-w), math.sin(-w)) + \
                a2 * complex(math.cos(-2 * w), math.sin(-2 * w))
            return abs(num / den)

        self.assertGreater(mag(c, 200.0), mag(c, 20000.0))


if __name__ == '__main__':
    unittest.main()
