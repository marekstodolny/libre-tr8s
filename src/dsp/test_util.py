# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Shared test fixtures for the DSP framework."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ir import Graph  # noqa: E402


def build_test_phasor_graph():
    g = Graph()
    p = g.state(0.0)
    q = g.wrap(g.add(p, g.const(0.25)))
    g.assign(p, q)
    g.output(q)
    return g


def build_test_mixer_graph():
    g = Graph()
    a = g.state(0.0)
    b = g.state(0.25)
    s = g.add(a, b)
    q = g.wrap(s)
    g.assign(a, q)
    g.assign(b, s)
    g.output(q)
    return g
