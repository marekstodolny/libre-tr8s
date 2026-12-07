# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s contributors <https://github.com/marekstodolny/libre-tr8s>
"""Hello-world voice: a phasor in [-1, 1), rendered through the emulator."""
import os
import sys
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from emu import Emulator  # noqa: E402
from ir import Graph  # noqa: E402
from schedule import schedule  # noqa: E402


def build_phasor(freq_hz, sample_rate=96000):
    if freq_hz <= 0 or freq_hz >= sample_rate / 2:
        raise ValueError("freq_hz must be in (0, sample_rate/2)")
    g = Graph()
    p = g.state(0.0)
    inc = g.const(2 * freq_hz / sample_rate)
    q = g.wrap(g.add(p, inc))
    g.assign(p, q)
    g.output(q)
    return g


def render(graph, ticks):
    return Emulator(schedule(graph)).samples(ticks)


def write_wav(path, samples, sample_rate=96000):
    frames = bytearray()
    for s in samples:
        v = max(-32768, min(32767, int(max(-1.0, min(1.0, s)) * 32768)))
        frames += v.to_bytes(2, "little", signed=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(bytes(frames))
