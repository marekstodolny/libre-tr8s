# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Dataflow IR: a typed value graph built by the user, structure only.

No numeric evaluation happens here. A later scheduler packs the graph into
instruction packets.
"""
import os
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raw import raw32  # noqa: E402


@dataclass(eq=False)
class Value:
    op: str            # primitive name, 'const', 'state', or 'idx_read'
    args: tuple        # operand Values
    const: float | None


class Graph:
    def __init__(self):
        self.nodes: list[Value] = []
        self.assignments: list[tuple[Value, Value]] = []
        self.out: Value | None = None
        self.banks: dict = {}        # bank id -> {index: raw word} (preloaded table data)
        self.bank_sizes: dict = {}   # bank id -> slot count (clamps the runtime index)
        self.bank_of: dict = {}      # id(idx_read node) -> bank id it reads
        self.idx_stores: list = []   # (scaled_index Value, data Value): runtime indexed writes to bank0

    def _node(self, op: str, args: tuple = (), const: float | None = None) -> Value:
        v = Value(op, args, const)
        self.nodes.append(v)
        return v

    def const(self, v: float) -> Value:
        return self._node('const', (), v)

    def add(self, a: Value, b: Value) -> Value:
        return self._node('add', (a, b))

    def wrap(self, a: Value) -> Value:
        return self._node('wrap', (a,))

    def rsub(self, a: Value, b: Value) -> Value:
        """b - a (A.rsub computes rY - rX; here a=X, b=Y)."""
        return self._node('rsub', (a, b))

    def mul(self, a: Value, b: Value) -> Value:
        return self._node('mul', (a, b))

    def macd(self, x: Value, y: Value, d: Value) -> Value:
        """x*y + d, fused (one truncation) -- A.macD."""
        return self._node('macd', (x, y, d))

    def fmad(self, x: Value, d: Value, y: Value) -> Value:
        """x*d + y, fused -- A.fmaD."""
        return self._node('fmad', (x, d, y))

    def fmsd(self, x: Value, d: Value, y: Value) -> Value:
        """-x*d + y, fused -- A.fmsD."""
        return self._node('fmsd', (x, d, y))

    def sum3(self, x: Value, y: Value, z: Value) -> Value:
        """x + y + z (three-input sum) -- A.sum8."""
        return self._node('sum3', (x, y, z))

    def cmac(self, x: Value, y: Value, c: Value, z: Value) -> Value:
        """x*y + c*z, fused (one truncation) -- M-class coefficient multiply-accumulate."""
        return self._node('cmac', (x, y, c, z))

    def tri(self, a: Value) -> Value:
        return self._node('tri', (a,))

    def shl(self, a: Value, k: int) -> Value:
        """a * 2**k, native B-class shift (k in 0..15). The shift amount rides in `const`."""
        assert 0 <= int(k) <= 15, 'shl amount must be 0..15'
        return self._node('shl', (a,), float(int(k)))

    def shr(self, a: Value, k: int) -> Value:
        """a * 2**-k, native B-class shift (k in 0..15)."""
        assert 0 <= int(k) <= 15, 'shr amount must be 0..15'
        return self._node('shr', (a,), float(int(k)))

    def shrn(self, a: Value, k: int) -> Value:
        """a * 2**-(16+k), native B-class shift (k in 0..15), the far-down range."""
        assert 0 <= int(k) <= 15, 'shrn amount must be 0..15'
        return self._node('shrn', (a,), float(int(k)))

    def frexp(self, a: Value) -> tuple:
        """Split `a` into (mantissa, exponent) with a = mantissa * 2**exponent and
        mantissa in [0.5, 1) -- the native two-output B-class op (math.frexp on silicon).

        Modelled as one producer node ('frexp') plus two projection nodes ('proj', output
        index 0 = mantissa, 1 = exponent). The scheduler emits a single frexp instruction
        that writes two registers; each projection aliases its register. Returns two Values;
        use either or both. (newton could surface the same way; frexp is the first.)"""
        f = self._node('frexp', (a,))
        return (self._node('proj', (f,), 0.0), self._node('proj', (f,), 1.0))

    def min(self, a: Value, b: Value) -> Value:
        return self._node('min', (a, b))

    def max(self, a: Value, b: Value) -> Value:
        return self._node('max', (a, b))

    def abs(self, a: Value) -> Value:
        return self._node('abs', (a,))

    def clamp(self, a: Value) -> Value:
        return self._node('clamp', (a,))

    def select(self, a: Value, b: Value, t: Value, f: Value) -> Value:
        """(a != b) ? t : f -- C.cond conditional select (!Z form). Lowers to a
        compare + a predicated two-move packet on hardware."""
        return self._node('select', (a, b, t, f))

    def wavetable(self, table, phase: Value) -> Value:
        """Read `table` at a runtime phase in [0, 1): table[floor(phase*len)].

        The silicon indexes bank0 as floor(h6*16384)+Y, so the phase is pre-scaled by
        len/16384 and the table preloaded into bank0; the scheduler lowers this to
        `hset h6 <- scaled` + `ldidx`.

        MULTIPLE tables per program share bank0 (the indexed transfer encodes no bank field):
        each wavetable() call appends its samples at the next free base offset, and that base is
        folded into the read's index (index = base + floor(phase*len)) with one fused `fmad`. The
        first table sits at base 0 and lowers to a plain `mul`, so a single-wavetable program is
        unchanged. Phase must stay in [0, 1); an out-of-range phase reads past the table (into the
        next table's slots), the caller's responsibility, as with filter headroom.
        """
        table = tuple(table)
        assert table, 'wavetable needs at least one sample'
        base = self._alloc_bank0(len(table), [raw32(v) for v in table])
        return self._idx_read(base, len(table), phase)

    def _alloc_bank0(self, size: int, words=None) -> int:
        """Reserve `size` slots in the shared bank0 (the only indexed bank), preloaded from `words`
        (zero-filled if omitted). Returns the base offset. Used by wavetable() and delay buffers."""
        bank0 = self.banks.setdefault(0, {})
        base = self.bank_sizes.get(0, 0)
        for i in range(size):
            bank0[base + i] = words[i] if words is not None else raw32(0.0)
        self.bank_sizes[0] = base + size
        return base

    def _scaled_index(self, base: int, size: int, phase: Value) -> Value:
        """Phase in [0,1) -> h6 value whose floor(h6*16384) is base + floor(phase*size). The base
        fold is exact (base,size <= 16384 = 2^14, so base/16384 and size/16384 are exact in f32)."""
        scale = self.const(size / 16384.0)
        if base:
            return self.fmad(phase, scale, self.const(base / 16384.0))   # phase*size/16384 + base/16384
        return self.mul(phase, scale)

    def _idx_read(self, base: int, size: int, phase: Value) -> Value:
        v = self._node('idx_read', (self._scaled_index(base, size, phase),))
        self.bank_of[id(v)] = 0
        return v

    def alloc_buffer(self, size: int, init: float = 0.0) -> int:
        """Reserve a writable `size`-slot region in bank0 (init-filled); written via idx_store,
        read via idx_load. Returns the base offset."""
        return self._alloc_bank0(size, [raw32(init)] * size)

    def _buf_h6(self, base: int, size: int, p_signed: Value) -> Value:
        """Signed ring pointer `p` in [-1,1) -> an h6 value whose floor(h6*16384) is
        base + floor((p*0.5+0.5)*size), with a +0.5 slot-centre bias. The bias matters because a
        ring pointer sits exactly on a slot boundary every tick, where a bare floor is one LSB from
        dropping to the slot below; +0.5 keeps the fixed-point index mid-slot. One fused op."""
        coef = 0.5 * size / 16384.0                          # p contributes p*0.5*size slots
        off = (0.5 * size + base + 0.5) / 16384.0            # +0.5*size (unipolar), +base, +0.5 centre
        return self.fmad(p_signed, self.const(coef), self.const(off))

    def idx_store(self, base: int, size: int, p_signed: Value, data: Value) -> None:
        """Store `data` into the bank0 ring [base, base+size) at the slot named by signed pointer
        `p_signed`. A side effect, applied once per tick (after reads), like a state assignment."""
        self.idx_stores.append((self._buf_h6(base, size, p_signed), data))

    def idx_load(self, base: int, size: int, p_signed: Value) -> Value:
        """Read the bank0 ring [base, base+size) at the slot named by signed pointer `p_signed`."""
        v = self._node('idx_read', (self._buf_h6(base, size, p_signed),))
        self.bank_of[id(v)] = 0
        return v

    def state(self, init: float) -> Value:
        return self._node('state', (), init)

    def assign(self, s: Value, v: Value) -> None:
        self.assignments.append((s, v))

    def output(self, v: Value) -> None:
        self.out = v
