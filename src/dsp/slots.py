# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Slot-array model for one DSP packet (spec sections 4.3/4.4).

A packet is a header word followed by body words; the last ``size`` body
words form the slot array.  Each slot word has at most one owner: an N word
(one per MAC unit), a REFERENCE (a data address a memory transfer points
at, named by ``Y = slot << 1``) or a FIXED word stated outright.  Immediate
operands are a separate MSB-first bit-stream laid over the whole array,
owner words included; where they meet owner bits the bits must agree.
Own implementation; cross-checked against the spec's worked examples.
"""

TRANSFER_MODE_FE = 0xFE


class SlotError(Exception):
    """A slot-array claim conflicts with an earlier one, or is out of range."""


class Occupant:
    N = "N"
    REF = "REF"
    IMM = "IMM"
    FIXED = "FIXED"

    def __init__(self, kind, value):
        self.kind = kind
        self.value = value

    def __repr__(self):
        return "Occupant(%s, %r)" % (self.kind, self.value)


def imm_bits_from_raw(raw32_value, nbits):
    """Top ``nbits`` of a 32-bit raw word, as an int."""
    if not 0 < nbits <= 32:
        raise SlotError("nbits %d out of range" % nbits)
    return (raw32_value & 0xFFFFFFFF) >> (32 - nbits)


class SlotArray:
    def __init__(self, base, size):
        self.base = base
        self.size = size
        self._owner = [None] * size          # Occupant or None
        self._bits = [[None] * 16 for _ in range(size)]  # None/0/1 per bit
        self._cursor = 0

    def _check(self, idx):
        if not 0 <= idx < self.size:
            raise SlotError("slot %d out of range (size %d)" % (idx, self.size))

    def _own(self, idx, kind, value):
        self._check(idx)
        value &= 0xFFFF
        cur = self._owner[idx]
        if cur is not None and cur.kind == Occupant.IMM:
            cur = None  # immediate-only word: bits checked below
        if cur is not None and (cur.value != value or cur.kind != kind):
            raise SlotError("slot %d already owned: %r vs %#06x" % (idx, cur, value))
        for i in range(16):
            b = (value >> (15 - i)) & 1
            if self._bits[idx][i] is not None and self._bits[idx][i] != b:
                raise SlotError("slot %d conflicts with immediate bits" % idx)
        if cur is None:
            self._owner[idx] = Occupant(kind, value)
            for i in range(16):
                self._bits[idx][i] = (value >> (15 - i)) & 1

    def take_n(self, values):
        if len(values) > self.size:
            raise SlotError("too many N words for %d slots" % self.size)
        for i, v in enumerate(values):
            self._own(i, Occupant.N, v)

    def claim_reference(self, slot_index, value):
        self._own(slot_index, Occupant.REF, value)

    def claim_fixed(self, slot_index, value):
        self._own(slot_index, Occupant.FIXED, value)

    def transfer_y(self, slot_index):
        self._check(slot_index)
        return slot_index << 1

    def overlay_immediate(self, bits, nbits, at_bit=None):
        if nbits <= 0:
            raise SlotError("nbits must be positive")
        if bits < 0 or bits >> nbits:
            raise SlotError("immediate %#x does not fit in %d bits" % (bits, nbits))
        sequential = at_bit is None
        pos = self._cursor if sequential else at_bit
        while sequential and pos % 16 == 0 and pos // 16 < self.size:
            o = self._owner[pos // 16]
            if o is None or o.kind != Occupant.REF:
                break
            pos += 16
        if pos < 0 or pos + nbits > self.size * 16:
            raise SlotError("immediate of %d bits at bit %d overruns array" % (nbits, pos))
        new = []
        for k in range(nbits):
            b = (bits >> (nbits - 1 - k)) & 1
            w, i = divmod(pos + k, 16)
            cur = self._bits[w][i]
            if cur is not None and cur != b:
                raise SlotError("immediate bit %d disagrees with slot %d" % (pos + k, w))
            new.append((w, i, b))
        for w, i, b in new:
            self._bits[w][i] = b
            if self._owner[w] is None:
                self._owner[w] = Occupant(Occupant.IMM, None)
        end = pos + nbits
        if sequential:
            self._cursor = end
        return end

    def words(self):
        out = []
        for w in range(self.size):
            v = 0
            for b in self._bits[w]:
                v = (v << 1) | (b or 0)
            out.append(v)
        return out
