# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s contributors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raw import raw32, unraw32  # noqa: E402
from primitives import PRIMS  # noqa: E402
from voices.phasor import build_phasor, render, write_wav  # noqa: E402


class TestPhasor(unittest.TestCase):
    def test_render_matches_quantised_reference(self):
        g = build_phasor(440.0)
        got = render(g, 400)
        inc = unraw32(raw32(2 * 440.0 / 96000))
        p, ref = raw32(0.0), []
        for _ in range(400):
            p = PRIMS['wrap'].semantic([PRIMS['add'].semantic([p, raw32(inc)])])
            ref.append(unraw32(p))
        self.assertEqual(got, ref)

    def test_freq_guard(self):
        for bad in (0.0, -1.0, 48000.0, 60000.0):
            with self.assertRaises(ValueError):
                build_phasor(bad)

    def test_wav_written(self):
        p = os.path.join(tempfile.mkdtemp(), 'phasor.wav')
        write_wav(p, render(build_phasor(440.0), 9600))
        with wave.open(p) as w:
            self.assertEqual(w.getnframes(), 9600)
            self.assertEqual(w.getnchannels(), 1)
            self.assertEqual(w.getsampwidth(), 2)


if __name__ == '__main__':
    unittest.main()
