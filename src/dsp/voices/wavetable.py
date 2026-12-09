# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Worked voice: a wavetable oscillator.

A phasor sweeps a read phase across a preloaded table and the runtime-indexed
memory read (hset h6 + ldidx on bank0) returns the sampled waveform. This is the
first voice to exercise the indexed-memory path end to end: DSL -> optimizer ->
scheduler (idx_read lowering) -> assembler (the T-class transfer) -> emulator,
sealed bit-exact against disassembly. Host-side only; no device bytes.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from compiler import render as _render  # noqa: E402
from dsl import Builder  # noqa: E402


def build(freq_hz, table, sample_rate=96000) -> Builder:
    """A wavetable oscillator at `freq_hz` reading `table` (one cycle, any length)."""
    if freq_hz <= 0 or freq_hz >= sample_rate / 2:
        raise ValueError("freq_hz must be in (0, sample_rate/2)")
    b = Builder()
    p = b.state(0.0)
    w = b.wrap(p + (2 * freq_hz / sample_rate))   # phasor in [-1, 1)
    b.assign(p, w)
    phase01 = w * 0.5 + 0.5                        # remap to [0, 1) for the table read
    b.output(b.wavetable(table, phase01))
    return b


def render(freq_hz, table, ticks, sample_rate=96000) -> list:
    """Build, compile (optimize + schedule) and emulate `ticks` samples."""
    return _render(build(freq_hz, table, sample_rate), ticks)
