# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""IR optimization pass: a naive value graph -> an equivalent, smaller graph.

Three bit-exact-preserving transforms, applied in one topological sweep:

  * constant folding  -- a primitive whose every operand is a constant is replaced
    by a single constant, computed with the SAME exact RAW semantics the emulator
    uses. Folding is applied only when the folded RAW word survives re-encoding
    (raw32(unraw32(w)) == w); otherwise the node is left for the scheduler, so the
    disasm<->emu seal stays exact.
  * common-subexpression elimination -- structurally identical nodes (same op and
    same canonical operands, or same constant RAW word) collapse to one.
  * dead-code elimination -- nodes not reachable from the output or any state
    assignment are dropped.

State nodes are never merged (each owns a distinct memory cell) and never folded.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ir import Graph, Value  # noqa: E402
from primitives import PRIMS  # noqa: E402
from raw import raw32, unraw32  # noqa: E402


def _topo(graph):
    order, seen = [], set()

    def visit(v):
        if id(v) in seen:
            return
        seen.add(id(v))
        for a in v.args:
            visit(a)
        order.append(v)

    for v in graph.nodes:
        visit(v)
    return order


def _reachable(roots):
    seen = set()
    stack = list(roots)
    while stack:
        v = stack.pop()
        if v is None or id(v) in seen:
            continue
        seen.add(id(v))
        stack.extend(v.args)
    return seen


def optimize(graph: Graph) -> Graph:
    """Return a new Graph equivalent to `graph` but const-folded, CSE'd and DCE'd."""
    assert graph.out is not None, 'graph has no output'
    new = Graph()
    cse: dict = {}          # canonical key -> new Value
    mapping: dict = {}      # id(old Value) -> new Value

    def const_node(raw_word: int) -> Value:
        key = ('const', raw_word)
        if key in cse:
            return cse[key]
        nv = new.const(unraw32(raw_word))
        cse[key] = nv
        return nv

    for v in _topo(graph):
        if v.op == 'state':
            mapping[id(v)] = new.state(v.const)     # never merged, never folded
            continue
        if v.op == 'const':
            mapping[id(v)] = const_node(raw32(v.const))
            continue

        nargs = tuple(mapping[id(a)] for a in v.args)

        if v.op == 'idx_read':
            # Preserve the wavetable's bank: carry its data and the node->bank map into the new
            # graph (keyed by the new node). CSE two reads only when they hit the same bank AND
            # the same (scaled) phase, since different tables scale the phase differently anyway.
            bank = graph.bank_of[id(v)]
            key = ('idx_read', id(nargs[0]), bank)
            if key in cse:
                mapping[id(v)] = cse[key]
                continue
            nv = new._node('idx_read', nargs)
            new.bank_of[id(nv)] = bank
            new.banks[bank] = dict(graph.banks[bank])
            new.bank_sizes[bank] = graph.bank_sizes[bank]
            cse[key] = nv
            mapping[id(v)] = nv
            continue

        if v.op in ('shl', 'shr', 'shrn'):
            # native shift: the amount rides in `const`; fold a constant input, else carry the amount
            # and key CSE on (op, src, amount) so two different shifts of one value never merge.
            from primitives import shift_word, SHIFT_MODE  # noqa: E402
            k = int(v.const)
            if nargs[0].op == 'const':
                try:
                    w = shift_word(raw32(nargs[0].const), SHIFT_MODE[v.op], k)
                except ValueError:
                    w = None
                if w is not None and raw32(unraw32(w)) == w:
                    mapping[id(v)] = const_node(w)
                    continue
            key = (v.op, id(nargs[0]), k)
            if key in cse:
                mapping[id(v)] = cse[key]
                continue
            nv = new._node(v.op, nargs, float(k))
            cse[key] = nv
            mapping[id(v)] = nv
            continue

        if v.op == 'proj':
            # projection of a multi-output op (frexp): carry the output index (in `const`) and
            # key CSE on (producer, index) so output 0 and output 1 of one producer never merge.
            idx = v.const
            key = ('proj', id(nargs[0]), idx)
            if key in cse:
                mapping[id(v)] = cse[key]
                continue
            nv = new._node('proj', nargs, idx)
            cse[key] = nv
            mapping[id(v)] = nv
            continue

        # Constant folding: every operand already a constant -> evaluate exactly.
        # Guards keep optimize() strictly behaviour-preserving: an unknown op is left
        # for the scheduler's own check; a RAW-overflow (ValueError) is NOT raised here
        # because the naive path defers it to emulation and never raises for a dead node;
        # an inexactly-re-encodable result is left as an op so the seal stays exact.
        if nargs and all(a.op == 'const' for a in nargs) and v.op in PRIMS:
            try:
                w = PRIMS[v.op].semantic([raw32(a.const) for a in nargs])
            except ValueError:
                w = None
            if w is not None and raw32(unraw32(w)) == w:
                mapping[id(v)] = const_node(w)
                continue
            # not folded: fall through to CSE

        key = (v.op, tuple(id(a) for a in nargs))
        if key in cse:
            mapping[id(v)] = cse[key]
            continue
        nv = new._node(v.op, nargs)
        cse[key] = nv
        mapping[id(v)] = nv

    for s, val in graph.assignments:
        new.assign(mapping[id(s)], mapping[id(val)])
    new.output(mapping[id(graph.out)])

    # Carry indexed stores (side effects): remap their index and data values. They are DCE roots
    # (not reachable from the output), and the bank0 buffer they write must survive even if no
    # idx_read above happened to carry it.
    for scaled, data in graph.idx_stores:
        new.idx_stores.append((mapping[id(scaled)], mapping[id(data)]))
    if graph.idx_stores and 0 in graph.banks:
        new.banks.setdefault(0, dict(graph.banks[0]))
        new.bank_sizes.setdefault(0, graph.bank_sizes[0])

    roots = ([new.out] + [s for s, _ in new.assignments] + [val for _, val in new.assignments]
             + [idx for idx, _ in new.idx_stores] + [data for _, data in new.idx_stores])
    keep = _reachable(roots)
    new.nodes = [v for v in new.nodes if id(v) in keep]
    return new
