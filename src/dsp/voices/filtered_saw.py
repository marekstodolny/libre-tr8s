# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Worked voice: a sawtooth through a designed two-pole low-pass.

The classic subtractive building block -- a bright ramp oscillator filtered by a
biquad whose coefficients come from `design.lowpass`. It exercises the whole public
stack at once: the expression front end (dsl), a library block (lib.biquad), filter
design (design), and the compiler/emulator. Host-side only.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import design  # noqa: E402
import lib  # noqa: E402
from compiler import render as _render  # noqa: E402
from dsl import Builder  # noqa: E402


def build(freq_hz, cutoff_hz, q=0.7071067811865476, sample_rate=96000) -> Builder:
    """A sawtooth in [-1, 1) at `freq_hz`, low-passed at `cutoff_hz`."""
    if freq_hz <= 0 or freq_hz >= sample_rate / 2:
        raise ValueError("freq_hz must be in (0, sample_rate/2)")
    b = Builder()
    p = b.state(0.0)
    saw = b.wrap(p + (2 * freq_hz / sample_rate))     # bright ramp oscillator
    b.assign(p, saw)
    coeffs = design.lowpass(cutoff_hz, sample_rate, q)
    b.output(lib.biquad(b, saw, *coeffs))
    return b


def render(freq_hz, cutoff_hz, ticks, q=0.7071067811865476, sample_rate=96000) -> list:
    """Build, compile (optimize + schedule) and emulate `ticks` samples."""
    return _render(build(freq_hz, cutoff_hz, q, sample_rate), ticks)
