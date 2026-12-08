# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Biquad coefficient design: cutoff / Q -> (b0, b1, b2, a1, a2) for lib.biquad.

Standard bilinear-transform ("RBJ cookbook") second-order sections, computed here
from scratch. Each function returns the five coefficients already normalised by a0,
in the order lib.biquad expects:

    y[n] = b0*x[n] + b1*x[n-1] + b2*x[n-2] - a1*y[n-1] - a2*y[n-2]

The design math is plain host-side arithmetic; it says nothing about the device and
is independent of the RAW number format. Quantisation to the chip's format happens
later, when the constants are loaded as graph nodes.
"""
import math


def _w0_alpha(fc, fs, q):
    if fs <= 0:
        raise ValueError("fs must be positive")
    if not 0.0 < fc < fs / 2:
        raise ValueError("fc must be in (0, fs/2)")
    if q <= 0.0:
        raise ValueError("q must be positive")
    w0 = 2.0 * math.pi * fc / fs
    return w0, math.cos(w0), math.sin(w0), math.sin(w0) / (2.0 * q)


def _norm(b0, b1, b2, a0, a1, a2):
    return (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def lowpass(fc, fs, q=0.7071067811865476):
    """Second-order low-pass (DC gain 1)."""
    _w0, cw, _sw, alpha = _w0_alpha(fc, fs, q)
    b1 = 1.0 - cw
    b0 = b2 = b1 / 2.0
    return _norm(b0, b1, b2, 1.0 + alpha, -2.0 * cw, 1.0 - alpha)


def highpass(fc, fs, q=0.7071067811865476):
    """Second-order high-pass (Nyquist gain 1, DC gain 0)."""
    _w0, cw, _sw, alpha = _w0_alpha(fc, fs, q)
    b0 = b2 = (1.0 + cw) / 2.0
    b1 = -(1.0 + cw)
    return _norm(b0, b1, b2, 1.0 + alpha, -2.0 * cw, 1.0 - alpha)


def bandpass(fc, fs, q=0.7071067811865476):
    """Second-order band-pass (0 dB peak gain at fc)."""
    _w0, cw, _sw, alpha = _w0_alpha(fc, fs, q)
    b0 = alpha
    b1 = 0.0
    b2 = -alpha
    return _norm(b0, b1, b2, 1.0 + alpha, -2.0 * cw, 1.0 - alpha)


def is_stable(coeffs):
    """True if the biquad poles lie strictly inside the unit circle.

    coeffs is (b0, b1, b2, a1, a2); stability depends only on a1, a2:
    |a2| < 1 and |a1| < 1 + a2 (the standard second-order triangle).
    """
    _b0, _b1, _b2, a1, a2 = coeffs
    return abs(a2) < 1.0 and abs(a1) < 1.0 + a2
