# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm import assemble, WINDOW_WORDS, AA_HEADER, _a_core  # noqa: E402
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

    def test_pack_off_by_default(self):
        # Two independent adds stay as two separate 0x0902 packets unless pack=True.
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('add', 3, (0, 1), None)], {}, 0, 4, {})
        w = assemble(prog)
        self.assertEqual(w[:4], [0x0902, _a_core(prog.ops[0]),
                                 0x0902, _a_core(prog.ops[1])])
        self.assertNotIn(AA_HEADER, w)

    def test_pack_fuses_independent_pair(self):
        # pack=True folds two independent A-class ops into one AA packet (header 0x1503).
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('mul', 3, (0, 1), None)], {}, 0, 4, {})
        w = assemble(prog, pack=True)
        self.assertEqual(w[:3], [AA_HEADER, _a_core(prog.ops[0]), _a_core(prog.ops[1])])

    def test_pack_refuses_raw_dependency(self):
        # op1 reads op0's result (r2): NOT independent, must stay unpacked even with pack=True.
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('add', 3, (2, 1), None)], {}, 0, 4, {})
        w = assemble(prog, pack=True)
        self.assertEqual(w[0], 0x0902)
        self.assertNotIn(AA_HEADER, w)

    def test_pack_refuses_war_and_waw(self):
        # WAR: op0 reads r3, op1 writes r3 -> unsafe. WAW: same dst -> unsafe.
        war = Program([ScheduledOp('add', 2, (3, 1), None),
                       ScheduledOp('add', 3, (0, 1), None)], {}, 0, 4, {})
        waw = Program([ScheduledOp('add', 2, (0, 1), None),
                       ScheduledOp('mul', 2, (1, 0), None)], {}, 0, 3, {})
        self.assertNotIn(AA_HEADER, assemble(war, pack=True))
        self.assertNotIn(AA_HEADER, assemble(waw, pack=True))

    def test_pack_noop_is_byte_identical(self):
        # pack=True on a program with no packable pair must equal pack=False byte-for-byte.
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('add', 3, (2, 1), None)], {}, 0, 4, {})  # dependent
        self.assertEqual(assemble(prog, pack=True), assemble(prog, pack=False))

    def test_pack_refuses_sum3_z_hazard(self):
        # sum3 reads its Z operand (r3); the next op writes r3 -> WAR via the Z slot, must refuse.
        prog = Program([ScheduledOp('sum3', 2, (0, 1, 3), None),   # reads r0,r1,r3
                        ScheduledOp('add', 3, (0, 1), None)], {}, 0, 4, {})  # writes r3
        self.assertNotIn(AA_HEADER, assemble(prog, pack=True))

    def test_pack_sum3_rsub_pair(self):
        # Two independent single-word A-class ops that are NOT add/mul (sum3 + rsub) still pack.
        prog = Program([ScheduledOp('sum3', 2, (0, 1, 1), None),
                        ScheduledOp('rsub', 3, (0, 1), None)], {}, 0, 4, {})
        w = assemble(prog, pack=True)
        self.assertEqual(w[:3], [AA_HEADER, _a_core(prog.ops[0]), _a_core(prog.ops[1])])

    def test_pack_refuses_non_a_neighbor(self):
        # A non-A-class neighbour (min) is never packable, even if register-independent.
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('min', 3, (0, 1), None)], {}, 0, 4, {})
        self.assertNotIn(AA_HEADER, assemble(prog, pack=True))

    def test_select_lowers_to_cmp_latch_cond(self):
        # select(a,b,t,f) with src=(a=0,b=1,t=2,f=3), dst=4 -> cmp + latch + predicated moves.
        from asm import (_cmp_core, _flagword, _condword, LATCH_PACKET,  # noqa: E402
                         CMP_HEADER, COND_HEADER)
        prog = Program([ScheduledOp('select', 4, (0, 1, 2, 3), None)], {}, 0, 5, {})
        w = assemble(prog)
        expect = ([CMP_HEADER, _cmp_core(0, 1), _flagword(1, 1)] + LATCH_PACKET +
                  [COND_HEADER, (4 << 12) | 0x0040 | 3,     # unit 1: dst <- f (r3)
                   (4 << 12) | 0x0040 | 2,                  # unit 2: dst <- t (r2)
                   _condword(4, 1, 2)])
        self.assertEqual(w[:len(expect)], expect)

    def test_select_reserves_r7(self):
        # r7 is the latch scratch; a select program needing reg 7 is refused.
        prog = Program([ScheduledOp('select', 7, (0, 1, 2, 3), None)], {}, 0, 8, {})
        with self.assertRaises(ValueError):
            assemble(prog)

    def test_newton_lowers(self):
        # newton D=0, D+1=1, Y=4 -> [0x0902, (0<<12)|0x0080|4] = [0x0902, 0x0084].
        prog = Program([ScheduledOp('newton', 0, (0, 1, 4), None)], {}, 0, 5, {})
        self.assertEqual(assemble(prog)[:2], [0x0902, 0x0084])

    def test_newton_rejects_nonconsecutive(self):
        prog = Program([ScheduledOp('newton', 0, (0, 2, 4), None)], {}, 0, 5, {})
        with self.assertRaises(ValueError):
            assemble(prog)

    def test_newton_rejects_dst_mismatch(self):
        prog = Program([ScheduledOp('newton', 1, (0, 1, 4), None)], {}, 0, 5, {})
        with self.assertRaises(ValueError):
            assemble(prog)

    def test_newton_rejects_dplus1_overflow(self):
        # D=7 would write r8 (D+1) -- beyond the 8-register file.
        prog = Program([ScheduledOp('newton', 7, (7, 8, 4), None)], {}, 0, 8, {})
        with self.assertRaises(ValueError):
            assemble(prog)

    def test_newton_rejects_y_out_of_range(self):
        prog = Program([ScheduledOp('newton', 0, (0, 1, 9), None)], {}, 0, 8, {})
        with self.assertRaises(ValueError):
            assemble(prog)

    def test_newton_rejects_y_aliasing(self):
        # rY overlapping D or D+1 collides two writes; HW behaviour unmeasured -> refuse.
        for y in (0, 1):
            prog = Program([ScheduledOp('newton', 0, (0, 1, y), None)], {}, 0, 5, {})
            with self.assertRaises(ValueError):
                assemble(prog)

    def test_newton_d6_boundary(self):
        # Positive boundary: D=6, D+1=7, Y=4 assembles (core (6<<12)|0x0080|4 = 0x6084).
        prog = Program([ScheduledOp('newton', 6, (6, 7, 4), None)], {}, 0, 8, {})
        self.assertEqual(assemble(prog)[:2], [0x0902, 0x6084])

    def test_select_n_regs_7_assembles(self):
        # Positive guard case: a select program that stays within r0..r6 assembles fine.
        prog = Program([ScheduledOp('select', 6, (0, 1, 2, 3), None)], {}, 0, 7, {})
        w = assemble(prog)
        self.assertEqual(w[0], 0x1b03)

    def test_non_select_8_regs_assembles(self):
        # Without select, r7 is a normal register: an 8-register program still assembles.
        prog = Program([ScheduledOp('add', 7, (0, 1), None)], {}, 0, 8, {})
        self.assertEqual(assemble(prog)[:2], [0x0902, (7 << 12) | 0x0c00 | (0 << 6) | 1])

    def test_select_matches_hw_confirmed_words(self):
        # The lowering reproduces the exact silicon-confirmed reg-move select (fact 3967):
        # cmp r3,r1 | latch | cond 4,1,2 | mov r0<-r5 | mov r0<-r6.
        # select dst=r0, a=r3, b=r1, t=r6, f=r5.
        from asm import _select_words  # noqa: E402
        self.assertEqual(
            _select_words(0, 3, 1, 6, 5),
            [0x1b03, 0xbe09, 0x99b1, 0x0903, 0x7050, 0x0000, 0x2d04, 0x0045, 0x0046, 0x0812])


if __name__ == '__main__':
    unittest.main()
