# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Composable DSP blocks for the expression front end.

Each block takes a `Builder` and input `Node`(s) and returns an output `Node`, so
blocks chain with ordinary function calls and operators. Every block is built from
the hardware-confirmed ops only; the one-sample delay is a state cell (read gives
the previous tick's value, the assignment sets the next), which is the z^-1 these
filters are made of. No native delay-memory form is used, so everything here
emulates exactly offline.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dsl import Builder, Node  # noqa: E402


def delay1(b: Builder, x: Node, init: float = 0.0) -> Node:
    """One-sample delay (z^-1): returns x from the previous tick (init on tick 0)."""
    s = b.state(init)
    b.assign(s, x)
    return s


def one_pole_lp(b: Builder, x: Node, k: float, init: float = 0.0) -> Node:
    """One-pole low-pass: y[n] = y[n-1] + k*(x[n] - y[n-1]), 0 < k <= 1.

    k is the smoothing coefficient (k=1 passes the input through; small k is slow).
    """
    if not 0.0 < k <= 1.0:
        raise ValueError("k must be in (0, 1]")
    y = b.state(init)
    nxt = y + (x - y) * k
    b.assign(y, nxt)
    return nxt


def one_pole_hp(b: Builder, x: Node, k: float, init: float = 0.0) -> Node:
    """One-pole high-pass: x minus its low-passed version."""
    return x - one_pole_lp(b, x, k, init)


def dc_block(b: Builder, x: Node, r: float = 0.995) -> Node:
    """DC blocker: y[n] = x[n] - x[n-1] + r*y[n-1], 0 < r < 1."""
    if not 0.0 < r < 1.0:
        raise ValueError("r must be in (0, 1)")
    xp = b.state(0.0)
    yp = b.state(0.0)
    y = (x - xp) + yp * r
    b.assign(xp, x)
    b.assign(yp, y)
    return y


def biquad(b: Builder, x: Node, b0, b1, b2, a1, a2) -> Node:
    """Direct-form-I biquad (two-pole, two-zero):

        y[n] = b0*x[n] + b1*x[n-1] + b2*x[n-2] - a1*y[n-1] - a2*y[n-2]

    The feed-forward delays come from `delay1`; the two feedback taps are state
    cells. Coefficients are the usual transfer-function constants (a0 normalised to
    1). Stability and headroom are the caller's responsibility -- a resonant setting
    can exceed the RAW range, which the emulator reports rather than silently clips.
    """
    x1 = delay1(b, x)
    x2 = delay1(b, x1)
    y1 = b.state(0.0)
    y2 = b.state(0.0)
    y = x * b0 + x1 * b1 + x2 * b2 - y1 * a1 - y2 * a2
    b.assign(y2, y1)     # y2 <- y[n-1] (the current y1) next tick
    b.assign(y1, y)      # y1 <- y[n]   next tick
    return y


def fir(b: Builder, x: Node, taps) -> Node:
    """Direct-form FIR: sum(taps[i] * x[n-i]). taps is a sequence of coefficients."""
    taps = list(taps)
    if not taps:
        raise ValueError("fir needs at least one tap")
    acc = x * taps[0]
    d = x
    for c in taps[1:]:
        d = delay1(b, d)
        acc = acc + d * c
    return acc
