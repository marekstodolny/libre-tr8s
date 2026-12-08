# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""440 Hz sine voice: folded phase -> own degree-7 odd polynomial."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ir import Graph  # noqa: E402
from sine_coeffs import derive  # noqa: E402
from voices.phasor import render, write_wav  # noqa: E402,F401


def build_sine(freq=440.0, sr=96000.0, coeffs=None):
    if freq <= 0 or freq >= sr / 2:
        raise ValueError("freq must be in (0, sr/2)")
    a0, a1, a2, a3 = coeffs if coeffs is not None else derive()
    g = Graph()
    p = g.state(0.0)
    np_ = g.wrap(g.add(p, g.const(2.0 * freq / sr)))
    x = g.mul(g.tri(p), g.const(math.pi / 2))  # current p, not np_
    uu = g.mul(x, x)
    P = g.const(a3)
    P = g.add(g.const(a2), g.mul(uu, P))
    P = g.add(g.const(a1), g.mul(uu, P))
    P = g.add(g.const(a0), g.mul(uu, P))
    g.assign(p, np_)
    g.output(g.mul(x, P))
    return g


if __name__ == "__main__":
    # Render a sine to a WAV so it can be heard offline. Usage:
    #   python3 voices/sine.py [path] [freq] [seconds]
    path = sys.argv[1] if len(sys.argv) > 1 else "sine440.wav"
    freq = float(sys.argv[2]) if len(sys.argv) > 2 else 440.0
    seconds = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
    sr = 96000
    write_wav(path, render(build_sine(freq, sr), int(seconds * sr)), sr)
    print(f"wrote {path}: {freq} Hz, {seconds}s @ {sr} Hz")
