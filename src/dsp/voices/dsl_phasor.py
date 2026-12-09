# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Worked example: the hello-world phasor authored with the expression front end,
compiled front-to-back (optimizer + scheduler) and rendered through the emulator.

This is the same signal as voices/phasor.py, but written as ordinary Python
arithmetic on Builder Nodes instead of raw Graph calls -- the end-to-end
demonstration that the DSL -> optimizer -> scheduler -> emulator path works.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from compiler import render as _render  # noqa: E402
from dsl import Builder  # noqa: E402


def build_phasor(freq_hz, sample_rate=96000) -> Builder:
    """A phasor in [-1, 1) authored with the DSL: p <- wrap(p + inc)."""
    if freq_hz <= 0 or freq_hz >= sample_rate / 2:
        raise ValueError("freq_hz must be in (0, sample_rate/2)")
    b = Builder()
    p = b.state(0.0)
    nxt = b.wrap(p + (2 * freq_hz / sample_rate))   # scalar lifts to a const
    b.assign(p, nxt)
    b.output(nxt)
    return b


def render(freq_hz, ticks, sample_rate=96000) -> list:
    """Build, compile (optimize + schedule) and emulate `ticks` samples."""
    return _render(build_phasor(freq_hz, sample_rate), ticks)
