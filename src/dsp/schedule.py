# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Scheduler and linear-scan allocator: IR Graph -> ordered Program.

Phase 1 is single-unit-per-packet: one op per packet, correct but not dense.

Op kinds (ScheduledOp.prim):
  'const'       dst <- imm
  'load_state'  dst <- memory word `cell` (imm = initial value)
  <primitive>   dst <- prim(src...)
  'store'       memory word `dst` <- register src[0]  (dst is a MEMORY WORD,
                not a register, for this kind only)
"""
import os
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ir import Graph, Value  # noqa: E402
from primitives import PRIMS  # noqa: E402


@dataclass
class ScheduledOp:
    prim: str
    dst: int
    src: tuple
    imm: float | None
    cell: int | None = None   # memory word, for 'load_state' only


@dataclass
class Program:
    ops: list
    state_cells: dict   # state Value -> memory word
    out_cell: int
    n_regs: int
    init: dict          # memory word -> initial value


def _topo(graph: Graph) -> list:
    order, seen = [], set()

    def visit(v: Value):
        if id(v) in seen:
            return
        seen.add(id(v))
        for a in v.args:
            visit(a)
        order.append(v)

    for v in graph.nodes:
        visit(v)
    return order


def schedule(graph: Graph) -> Program:
    assert graph.out is not None, 'graph has no output'
    order = _topo(graph)
    stored = [v for _, v in graph.assignments] + [graph.out]
    assert len({id(s) for s, _ in graph.assignments}) == len(graph.assignments), \
        'state assigned more than once'

    # Last-use index per value, in terms of op position. Node ops come first
    # (position == index in order); stores come after, at len(order)+k.
    last_use = {}
    for i, v in enumerate(order):
        for a in v.args:
            last_use[id(a)] = i
    for k, v in enumerate(stored):
        last_use[id(v)] = len(order) + k

    state_cells, init, nxt = {}, {}, 0
    for v in order:
        if v.op == 'state':
            state_cells[v] = nxt
            init[nxt] = v.const
            nxt += 1
    out_cell = nxt

    ops, reg_of = [], {}
    free, n_regs = [], 0

    def alloc():
        nonlocal n_regs
        if free:
            return free.pop(0)   # lowest-numbered freed register first
        n_regs += 1
        return n_regs - 1

    def release_after(pos, regs_read):
        # free registers whose last consumer is the op at `pos`
        for v in regs_read:
            if last_use[id(v)] == pos and reg_of[id(v)] not in free:
                free.append(reg_of[id(v)])
        free.sort()

    for i, v in enumerate(order):
        # dst allocated BEFORE sources are released: dst never aliases a src.
        dst = alloc()
        reg_of[id(v)] = dst
        if v.op == 'const':
            ops.append(ScheduledOp('const', dst, (), v.const))
        elif v.op == 'state':
            ops.append(ScheduledOp('load_state', dst, (), v.const, state_cells[v]))
        else:
            assert v.op in PRIMS, f'unknown op {v.op}'
            assert v.op not in ('cond', 'flag'), 'conditional ops unsupported in Phase 1'
            assert len(v.args) == PRIMS[v.op].arity
            ops.append(ScheduledOp(v.op, dst, tuple(reg_of[id(a)] for a in v.args), None))
        release_after(i, v.args)
        if id(v) not in last_use:        # dead value: free immediately
            free.append(dst)
            free.sort()

    for k, (s, v) in enumerate(graph.assignments):
        # state feedback cell uses the 0x0ff0 port (store_state); the output below uses the
        # 0x0fe0 data port. HW: load_state only reads back a store_state write, never a store.
        ops.append(ScheduledOp('store_state', state_cells[s], (reg_of[id(v)],), None))
        release_after(len(order) + k, (v,))
    ops.append(ScheduledOp('store', out_cell, (reg_of[id(graph.out)],), None))

    return Program(ops, state_cells, out_cell, n_regs, init)
