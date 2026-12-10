# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Native delay-tap (tapreq, mode 0xa9) and its f6c ring-address companion.

Encoding is silicon-measured on a live 3.0e unit (local lab notes; the behavioural facts are:
tapreq reads the hardware delay ring at floor(tap address) and returns the raw integer sample;
f6c computes rD <- (rD + h4) mod 512). The stock corpus words these tap slots identically bar the
register nibble: r3 tap = 0x3a90, its f6 companion = 0xbf6c (register-matched, not adjacency).

This seals the ENCODING (assembler emit <-> independent disassembler decode). The composable
emulator ring model is deferred -- the shipped delay/delay_mod_frac family already covers the
sub-sample tap behaviour on the bank0 software ring.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm import _emit_one  # noqa: E402
from disasm import disassemble  # noqa: E402
from schedule import ScheduledOp  # noqa: E402


class TestTapreqEncoding(unittest.TestCase):
    def test_f6c_word_matches_silicon(self):
        # f6c on rD = [0x0a02, ((8+D)<<12)|0x0F6C]; D=3 -> 0xbf6c (stock corpus), D=0 -> 0x8f6c.
        self.assertEqual(_emit_one(ScheduledOp('f6c', 3, (3,), None)), [0x0A02, 0xBF6C])
        self.assertEqual(_emit_one(ScheduledOp('f6c', 0, (0,), None)), [0x0A02, 0x8F6C])

    def test_tapreq_word_matches_silicon(self):
        # tapreq rR = [0x0c02, (R<<12)|0x0A90|Y]; R=3,Y=0 -> 0x3a90 (stock corpus), R=4 -> 0x4a90.
        self.assertEqual(_emit_one(ScheduledOp('tapreq', 3, (3,), None, y=0)), [0x0C02, 0x3A90])
        self.assertEqual(_emit_one(ScheduledOp('tapreq', 4, (4,), None, y=0)), [0x0C02, 0x4A90])

    def test_f6c_roundtrips(self):
        for d in range(8):
            words = _emit_one(ScheduledOp('f6c', d, (d,), None))
            ops = disassemble(words)
            self.assertEqual(len(ops), 1)
            self.assertEqual(ops[0].prim, 'f6c')
            self.assertEqual(ops[0].dst, d)
            self.assertEqual(ops[0].src, (d,))

    def test_tapreq_roundtrips(self):
        for r in range(8):
            words = _emit_one(ScheduledOp('tapreq', r, (r,), None, y=0))
            ops = disassemble(words)
            self.assertEqual(len(ops), 1)
            self.assertEqual(ops[0].prim, 'tapreq')
            self.assertEqual(ops[0].src, (r,))
            self.assertEqual(ops[0].y, 0)

    def test_tap_slot_sequence_roundtrips(self):
        # a full native tap slot: hset h5 (dest word), f6c (ring base add), tapreq (the fetch).
        slot = (_emit_one(ScheduledOp('hset', 5, (1,), None))
                + _emit_one(ScheduledOp('f6c', 3, (3,), None))
                + _emit_one(ScheduledOp('tapreq', 3, (3,), None, y=0)))
        ops = disassemble(slot)
        self.assertEqual([o.prim for o in ops], ['hset', 'f6c', 'tapreq'])
        self.assertEqual(ops[0].dst, 5)       # h5
        self.assertEqual(ops[2].src, (3,))    # tap address register


if __name__ == '__main__':
    unittest.main()
