# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm import assemble, WINDOW_WORDS  # noqa: E402
from raw import unraw32  # noqa: E402
from schedule import schedule, Program, ScheduledOp  # noqa: E402
from test_util import build_test_phasor_graph  # noqa: E402

MNEMONIC = {'const': 'mov', 'load_state': 'load', 'add': 'add',
            'wrap': 'wrap', 'store': 'store'}


def decode(words):
    """Minimal local decoder: list of (mnemonic, literal words)."""
    out, i = [], 0
    while i < len(words):
        h = words[i]
        if h < 32:
            i += 1
            continue
        core = words[i + 1]
        if h == 0x0904:
            out.append(('mov', (words[i + 2], words[i + 3])))
            i += 4
        elif h == 0x0902:
            op = (core >> 9) & 7
            out.append(({0: 'mov', 6: 'add'}[op], ()))
            i += 2
        elif h == 0x0a02:
            out.append(('wrap', ()))
            i += 2
        elif h == 0x0c03:
            out.append(('store' if (core >> 12) >= 8 else 'load', (words[i + 2],)))
            i += 3
        else:
            raise AssertionError(f'unknown header {h:#06x}')
    return out


class TestAsm(unittest.TestCase):
    def test_phasor_roundtrip(self):
        prog = schedule(build_test_phasor_graph())
        words = assemble(prog)
        self.assertIsInstance(words, list)
        self.assertTrue(all(isinstance(w, int) and 0 <= w <= 0xffff for w in words))
        self.assertEqual(len(words), WINDOW_WORDS)
        dec = decode(words)
        self.assertEqual([m for m, _ in dec], [m for o in prog.ops for m in self._mn(o)])
        mov = [lit for m, lit in dec if m == 'mov'][0]
        self.assertEqual(unraw32((mov[0] << 16) | mov[1]), 0.25)

    @staticmethod
    def _mn(op):
        # a wrap with dst != src is lowered to A.mov.r + in-place wrap (Ruling W)
        if op.prim == 'wrap' and op.dst != op.src[0]:
            return 'mov', 'wrap'
        return (MNEMONIC[op.prim],)

    def test_wrap_distinct_regs_emits_copy(self):
        prog = Program([ScheduledOp('wrap', 3, (1,), None)], {}, 0, 4, {})
        dec = decode(assemble(prog))
        self.assertEqual([m for m, _ in dec], ['mov', 'wrap'])

    def test_mul_word(self):
        prog = Program([ScheduledOp('mul', 2, (0, 1), None)], {}, 0, 3, {})
        self.assertEqual(assemble(prog)[:2], [0x0902, (2 << 12) | 0x0400 | (0 << 6) | 1])

    def test_tri_distinct_regs_emits_copy(self):
        prog = Program([ScheduledOp('tri', 3, (1,), None)], {}, 0, 4, {})
        w = assemble(prog)
        self.assertEqual(w[:4], [0x0902, (3 << 12) | 0x0040 | 1,
                                 0x0a02, ((8 + 3) << 12) | 0x0ee0 | (8 | 3)])

    def test_tri_in_place(self):
        prog = Program([ScheduledOp('tri', 5, (5,), None)], {}, 0, 6, {})
        self.assertEqual(assemble(prog)[:2], [0x0a02, ((8 + 5) << 12) | 0x0ee0 | (8 | 5)])

    def test_reg_ceiling(self):
        with self.assertRaises(ValueError):
            assemble(Program([], {}, 0, 9, {}))


if __name__ == '__main__':
    unittest.main()
