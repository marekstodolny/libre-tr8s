# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""The front-to-back entry point: a signal graph -> a scheduled DSP Program.

`compile_graph` is the whole toolchain's keystone: it runs the IR optimizer
(constant folding, CSE, dead-code elimination) and then the scheduler/allocator,
so a program produced here is the optimized lowering. It accepts either a raw
ir.Graph or a dsl.Builder (whose `.graph` it reads). The result is bit-exact to
the un-optimized schedule -- the optimizer is behaviour-preserving -- just smaller.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ir import Graph  # noqa: E402
from optimize import optimize  # noqa: E402
from schedule import schedule, Program  # noqa: E402
from emu import Emulator  # noqa: E402
from asm import assemble  # noqa: E402


def _as_graph(source) -> Graph:
    if isinstance(source, Graph):
        return source
    graph = getattr(source, 'graph', None)   # e.g. a dsl.Builder
    if isinstance(graph, Graph):
        return graph
    raise TypeError(f'compile source must be an ir.Graph or a Builder, got {type(source).__name__}')


def compile_graph(source) -> Program:
    """Optimize then schedule `source` (an ir.Graph or a dsl.Builder) to a Program."""
    return schedule(optimize(_as_graph(source)))


def render(source, ticks: int) -> list:
    """Compile `source` and emulate it for `ticks` samples."""
    return Emulator(compile_graph(source)).samples(ticks)


def compile_words(source, pack: bool = True) -> list:
    """Compile `source` all the way to microcode words.

    Optimizes, schedules, and assembles into the install window. `pack=True` (the
    default) runs the look-ahead AA packer, fusing independent A-class op pairs into
    shared packets for a denser program; `pack=False` emits one op per packet.
    """
    return assemble(compile_graph(source), pack=pack)
