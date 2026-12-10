# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Scheduler and linear-scan allocator: IR Graph -> ordered Program.

Phase 1 is single-unit-per-packet: one op per packet, correct but not dense.

Op kinds (ScheduledOp.prim):
  'const'       dst <- imm
  'load_state'  dst <- memory word `cell` via the state port 0x0ff0 (imm = initial value)
  'load'        dst <- memory word `cell` via the data port 0x0fe0 (pairs with `store`)
  <primitive>   dst <- prim(src...)
  'store'       memory word `dst` <- register src[0]  (dst is a MEMORY WORD,
                not a register, for this kind only)
"""
import os
import sys
from dataclasses import dataclass, field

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
    bank: int | None = None   # indexed bank id, for 'stidx'/'ldidx'/'tapreq'
    y: int = 0                # Y offset added to the runtime index


@dataclass
class Program:
    ops: list
    state_cells: dict   # state Value -> memory word
    out_cell: int
    n_regs: int
    init: dict          # memory word -> initial value
    banks: dict = field(default_factory=dict)   # bank id -> {index: initial raw word}
    bank_sizes: dict = field(default_factory=dict)   # bank id -> slot count (clamps index); unbounded if absent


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


def schedule(graph: Graph, max_regs: int = 8) -> Program:
    assert graph.out is not None, 'graph has no output'
    assert max_regs >= 5, 'register budget must exceed the largest op arity (cmac=4) plus a result'
    if any(v.op == 'select' for v in graph.nodes):
        # asm reserves r7 as the select latch scratch, so a spilling program that also uses
        # select must keep the budget at 7 or the allocator would hand out r7 and assemble would
        # reject it. Cap here rather than fail loudly at assemble time.
        max_regs = min(max_regs, 7)
    order = _topo(graph)
    assert len({id(s) for s, _ in graph.assignments}) == len(graph.assignments), \
        'state assigned more than once'

    # Tick-end side effects, in emission order: indexed stores (read-before-write for a delay),
    # then state assignments, then the output store. Each reads one or two values that must stay
    # live until its position.
    side = ([('idx', idx, data) for (idx, data) in graph.idx_stores]
            + [('assign', s, v) for (s, v) in graph.assignments]
            + [('out', graph.out, None)])

    # Last-use index per value, in terms of op position. Node ops come first (position == index in
    # order); side effects come after, at len(order)+pos, taking the MAX over all uses.
    last_use = {}
    for i, v in enumerate(order):
        for a in v.args:
            last_use[id(a)] = i
    for pos, item in enumerate(side):
        for val in item[1:]:
            if isinstance(val, Value):
                last_use[id(val)] = max(last_use.get(id(val), -1), len(order) + pos)

    state_cells, init, nxt = {}, {}, 0
    for v in order:
        if v.op == 'state':
            state_cells[v] = nxt
            init[nxt] = v.const
            nxt += 1
    out_cell = nxt

    ops, reg_of = [], {}
    free, n_regs = [], 0
    spilled = {}                 # id(v) -> scratch cell holding v (v is NOT in a register)
    live = set()                 # id(v) for values currently in a register
    scratch_free, scratch_next = [], out_cell + 1

    def new_scratch():
        nonlocal scratch_next
        if scratch_free:
            return scratch_free.pop(0)
        c = scratch_next
        # the cell index rides in `0xa000 | cell` (asm), a 12-bit field; keep cells clear of it.
        assert c < 0x1000, 'program needs too many scratch cells for the 12-bit cell field'
        scratch_next += 1
        return c

    def alloc(protect):
        # a free register, spilling the live value with the furthest last use (never one in
        # `protect`, the sources of the op being built) to a scratch state cell when the budget
        # is full. The 0x0ff0 state port forwards within a tick, so store_state then a later
        # load_state reloads the exact value (measured on HW).
        nonlocal n_regs
        if free:
            return free.pop(0)
        if n_regs < max_regs:
            n_regs += 1
            return n_regs - 1
        cand = [i for i in live if i not in protect]
        assert cand, 'register budget too small for this op'
        victim = max(cand, key=lambda i: last_use.get(i, -1))
        cell = new_scratch()
        ops.append(ScheduledOp('store_state', cell, (reg_of[victim],), None))
        r = reg_of.pop(victim)
        live.discard(victim)
        spilled[victim] = cell
        return r

    def ensure(vid, protect):
        # reload `vid` into a register if it was spilled; else it is already live.
        if vid in spilled:
            cell = spilled.pop(vid)
            r = alloc(protect)
            ops.append(ScheduledOp('load_state', r, (), None, cell))
            reg_of[vid] = r
            live.add(vid)
            scratch_free.append(cell)

    def release_after(pos, regs_read):
        # every source is reloaded before its last use, so a value is always in a register here;
        # the `vid in reg_of` guard is defensive and the `not in free` guard makes duplicate args safe.
        for v in regs_read:
            vid = id(v)
            if last_use[vid] == pos and vid in reg_of and reg_of[vid] not in free:
                free.append(reg_of[vid])
                live.discard(vid)
        free.sort()

    # Multi-output ops (frexp): a producer node writes two registers; two 'proj' nodes alias
    # output 0 (mantissa) and 1 (exponent). Record which outputs are actually consumed (post-DCE),
    # so an unused output's register is reclaimed immediately rather than leaked.
    used_out = {}
    for v in order:
        if v.op == 'proj':
            used_out.setdefault(id(v.args[0]), set()).add(int(v.const))
    producer_regs = {}               # id(producer) -> {output index: register}

    for i, v in enumerate(order):
        arg_ids = {id(a) for a in v.args}
        for a in v.args:                 # reload any spilled source first, protecting the rest
            ensure(id(a), arg_ids)
        if v.op == 'proj':
            # a projection owns no instruction: it aliases the producer's output register and
            # carries that register's liveness from here (release_after frees it at its last use).
            reg_of[id(v)] = producer_regs[id(v.args[0])][int(v.const)]
            live.add(id(v))
            release_after(i, v.args)
            if id(v) not in last_use:     # dead projection: hand its register back now
                free.append(reg_of[id(v)]); free.sort(); live.discard(id(v))
            continue
        if v.op == 'frexp':
            # two writes in one instruction: mantissa -> m_reg (dst), exponent -> e_reg (y).
            x = reg_of[id(v.args[0])]
            m_reg = alloc(arg_ids)
            e_reg = alloc(arg_ids | {m_reg})
            ops.append(ScheduledOp('frexp', m_reg, (x,), None, y=e_reg))
            outs = used_out.get(id(v), set())
            regs = {}
            for idx, r in ((0, m_reg), (1, e_reg)):
                if idx in outs:
                    regs[idx] = r        # reserved (not free, not live) until its proj claims it
                else:
                    free.append(r)       # output not consumed: reclaim the register
            free.sort()
            producer_regs[id(v)] = regs
            release_after(i, v.args)
            continue
        dst = alloc(arg_ids)             # dst must not evict a source of this op
        reg_of[id(v)] = dst
        live.add(id(v))
        if v.op == 'const':
            ops.append(ScheduledOp('const', dst, (), v.const))
        elif v.op == 'state':
            ops.append(ScheduledOp('load_state', dst, (), v.const, state_cells[v]))
        elif v.op == 'idx_read':
            # wavetable read: set h6 from the (pre-scaled) phase register, then ldidx the sample.
            ph = reg_of[id(v.args[0])]
            ops.append(ScheduledOp('hset', 6, (ph,), None))
            ops.append(ScheduledOp('ldidx', dst, (), None, bank=graph.bank_of[id(v)], y=0))
        elif v.op in ('shl', 'shr', 'shrn'):
            # native B-class shift: one src, the 4-bit shift amount carried in the node's const.
            ops.append(ScheduledOp(v.op, dst, (reg_of[id(v.args[0])],), None, y=int(v.const)))
        else:
            assert v.op in PRIMS, f'unknown op {v.op}'
            assert v.op not in ('cond', 'flag'), 'conditional ops unsupported in Phase 1'
            assert len(v.args) == PRIMS[v.op].arity
            ops.append(ScheduledOp(v.op, dst, tuple(reg_of[id(a)] for a in v.args), None))
        release_after(i, v.args)
        if id(v) not in last_use:        # dead value: free immediately
            free.append(dst)
            free.sort()
            live.discard(id(v))

    for pos, item in enumerate(side):
        if item[0] == 'idx':
            # indexed write: hset h6 <- index register, then stidx bank0 <- data register. Each
            # indexed access carries its own hset immediately before it, so sharing h6 with a
            # wavetable/buffer read in the same tick is safe (set-use, set-use).
            _, idx_val, data_val = item
            ensure(id(idx_val), {id(data_val)})
            ensure(id(data_val), {id(idx_val)})
            ops.append(ScheduledOp('hset', 6, (reg_of[id(idx_val)],), None))
            ops.append(ScheduledOp('stidx', 0, (reg_of[id(data_val)],), None, bank=0, y=0))
            release_after(len(order) + pos, (idx_val, data_val))
        elif item[0] == 'assign':
            # state feedback cell uses the 0x0ff0 port (store_state); the output below uses the
            # 0x0fe0 data port. HW: load_state only reads back a store_state write, never a store.
            _, s, v = item
            ensure(id(v), set())
            ops.append(ScheduledOp('store_state', state_cells[s], (reg_of[id(v)],), None))
            release_after(len(order) + pos, (v,))
        else:   # 'out'
            ensure(id(graph.out), set())
            ops.append(ScheduledOp('store', out_cell, (reg_of[id(graph.out)],), None))

    return Program(ops, state_cells, out_cell, n_regs, init,
                   dict(graph.banks), dict(graph.bank_sizes))
