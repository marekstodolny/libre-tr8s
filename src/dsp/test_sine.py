# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm import assemble  # noqa: E402
from disasm import run_words  # noqa: E402
from emu import Emulator  # noqa: E402
from schedule import schedule  # noqa: E402
from sine_coeffs import derive  # noqa: E402
from voices.sine import build_sine, render, write_wav  # noqa: E402

FREQ, SR = 440.0, 96000.0


class TestSine(unittest.TestCase):
    def test_derive(self):
        c = derive()
        self.assertEqual(len(c), 4)
        self.assertTrue(all(isinstance(v, float) for v in c))
        worst = 0.0
        for i in range(2001):
            x = -math.pi / 2 + math.pi * i / 2000
            u = x * x
            p = x * (c[0] + u * (c[1] + u * (c[2] + u * c[3])))
            worst = max(worst, abs(p - math.sin(x)))
        self.assertLessEqual(worst, 1e-4)

    def test_sine_matches_math(self):
        n = 2 * round(SR / FREQ)
        s = Emulator(schedule(build_sine())).samples(n)
        self.assertEqual(s[0], 0.0)
        err = max(abs(s[i] - math.sin(2 * math.pi * FREQ * i / SR)) for i in range(n))
        print("max sine err", err)
        self.assertLessEqual(err, 5e-3)

    def test_disasm_seal(self):
        prog = schedule(build_sine())
        n = 300
        self.assertEqual(run_words(assemble(prog), prog.init, prog.out_cell, n),
                         Emulator(prog).samples(n))

    def test_regs_and_assemble(self):
        prog = schedule(build_sine())
        self.assertLessEqual(prog.n_regs, 8)
        assemble(prog)

    def test_wav(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.wav")
            write_wav(p, render(build_sine(), 100))
            self.assertGreater(os.path.getsize(p), 44)


if __name__ == "__main__":
    unittest.main()
