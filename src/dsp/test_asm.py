# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm import assemble, WINDOW_WORDS, AA_HEADER, AB_HEADER, _a_core, _b_core  # noqa: E402
from disasm import run_words  # noqa: E402
from emu import Emulator  # noqa: E402
from raw import unraw32  # noqa: E402
from schedule import schedule, Program, ScheduledOp  # noqa: E402
from test_util import build_test_phasor_graph  # noqa: E402

MNEMONIC = {'const': 'mov', 'load_state': 'load', 'add': 'add',
            'wrap': 'wrap', 'store': 'store', 'store_state': 'store'}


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

    def test_pack_ab_mixes_a_and_b(self):
        # An independent A-class op (add) and a single-word B-class op (min) pack into one
        # AB packet (header 0x1603, A word first then B word) -- HW-confirmed slot-free.
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('min', 3, (0, 1), None)], {}, 0, 4, {})
        w = assemble(prog, pack=True)
        self.assertEqual(w[:3], [AB_HEADER, _a_core(prog.ops[0]), _b_core(prog.ops[1])])
        self.assertNotIn(AA_HEADER, w)

    def test_pack_ab_b_anchor_a_partner(self):
        # Order-independent: a B op first, then an independent A op, still packs AB with the
        # A word placed first (the measured class layout), not in source order.
        prog = Program([ScheduledOp('max', 2, (0, 1), None),
                        ScheduledOp('mul', 3, (0, 1), None)], {}, 0, 4, {})
        w = assemble(prog, pack=True)
        self.assertEqual(w[:3], [AB_HEADER, _a_core(prog.ops[1]), _b_core(prog.ops[0])])

    def test_pack_ab_refuses_dependent(self):
        # The min reads the add's result (r2): a RAW dependency -- must NOT pack into AB.
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('min', 3, (2, 1), None)], {}, 0, 4, {})
        w = assemble(prog, pack=True)
        self.assertNotIn(AB_HEADER, w)
        self.assertNotIn(AA_HEADER, w)

    def test_pack_refuses_two_b_ops(self):
        # Two B-class ops (min + max) are never packed together: BB is unmeasured.
        prog = Program([ScheduledOp('min', 2, (0, 1), None),
                        ScheduledOp('max', 3, (0, 1), None)], {}, 0, 4, {})
        w = assemble(prog, pack=True)
        self.assertNotIn(AB_HEADER, w)
        self.assertNotIn(AA_HEADER, w)

    def test_pack_ab_seal_matches_emulation(self):
        # Strong check: a packed program mixing A and min/max, disassembled and emulated,
        # equals the naive emulation of the same program.
        from disasm import run_words  # noqa: E402
        from emu import Emulator  # noqa: E402
        prog = Program([ScheduledOp('const', 0, (), 0.1),
                        ScheduledOp('const', 1, (), 0.4),
                        ScheduledOp('add', 2, (0, 1), None),      # -> 0.5
                        ScheduledOp('min', 3, (0, 1), None),      # -> 0.1, independent -> AB
                        ScheduledOp('max', 4, (0, 1), None),      # -> 0.4, independent of the mul below
                        ScheduledOp('mul', 5, (0, 1), None),      # pairs with the max -> AB
                        ScheduledOp('store', 0, (2,), None)], {}, 0, 6, {})
        packed = assemble(prog, pack=True)
        self.assertIn(AB_HEADER, packed)
        self.assertEqual(run_words(packed, {}, 0, 1), Emulator(prog).samples(1))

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

    def test_pack_hoists_nonadjacent_independent(self):
        # add r2 and mul r4 are independent but separated by an independent const r3.
        # Look-ahead packing hoists the mul back to share the add's AA packet.
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('const', 3, (), 0.3),
                        ScheduledOp('mul', 4, (0, 1), None)], {}, 0, 5, {})
        w = assemble(prog, pack=True)
        self.assertEqual(w[:3], [AA_HEADER, _a_core(prog.ops[0]), _a_core(prog.ops[2])])
        self.assertEqual(w.count(AA_HEADER), 1)

    def test_pack_no_hoist_across_raw_dependency(self):
        # The const between writes r0, which the mul reads: hoisting the mul before it
        # would change the mul's r0 input, so it must NOT be hoisted.
        prog = Program([ScheduledOp('add', 2, (3, 1), None),
                        ScheduledOp('const', 0, (), 0.3),
                        ScheduledOp('mul', 4, (0, 1), None)], {}, 0, 5, {})
        self.assertNotIn(AA_HEADER, assemble(prog, pack=True))

    def test_pack_no_hoist_across_select_barrier(self):
        # A select sits between two independent A-ops; packing must not cross it.
        prog = Program([ScheduledOp('add', 2, (0, 1), None),
                        ScheduledOp('select', 3, (0, 1, 4, 5), None),
                        ScheduledOp('mul', 6, (0, 1), None)], {}, 0, 7, {})
        self.assertNotIn(AA_HEADER, assemble(prog, pack=True))

    def test_pack_hoist_seal_matches_emulation(self):
        # The strong check: a packed program with a hoisted partner, disassembled and
        # emulated, equals the naive emulation of the same program.
        from disasm import run_words  # noqa: E402
        from emu import Emulator  # noqa: E402
        prog = Program([ScheduledOp('const', 0, (), 0.1),
                        ScheduledOp('const', 1, (), 0.2),
                        ScheduledOp('add', 2, (0, 1), None),      # -> 0.3
                        ScheduledOp('const', 3, (), 0.9),         # independent filler
                        ScheduledOp('mul', 4, (0, 1), None),      # independent, hoistable
                        ScheduledOp('store', 0, (2, ), None)], {}, 0, 5, {})
        packed = assemble(prog, pack=True)
        self.assertEqual(packed.count(AA_HEADER), 1)              # the add+mul fused
        self.assertEqual(run_words(packed, {}, 0, 1), Emulator(prog).samples(1))

    def test_fused_dst_aliasing_operand_rejected(self):
        # Guard: a macd whose dst differs from the accumulator but aliases a multiply
        # operand would be clobbered by the copy; assembling it must fail loudly rather
        # than emit silently wrong words. (The scheduler never allocates such a dst.)
        prog = Program([ScheduledOp('macd', 1, (1, 0, 2), None)], {}, 0, 3, {})
        with self.assertRaises(ValueError):
            assemble(prog)

    def test_fused_inplace_and_distinct_ok(self):
        # The valid forms still assemble: in-place (dst==acc) and dst distinct from all src.
        assemble(Program([ScheduledOp('macd', 1, (0, 2, 1), None)], {}, 0, 3, {}))   # d==dst
        assemble(Program([ScheduledOp('macd', 3, (0, 2, 1), None)], {}, 0, 4, {}))   # dst∉src

    def test_state_store_uses_0x0ff0_output_uses_0x0fe0(self):
        # HW: load_state (0x0ff0 port) only reads back a store_state (0x0ff0) write, never a data
        # store (0x0fe0). So a state feedback write must emit 0x0ff0; the host-readable output 0x0fe0.
        prog = Program([ScheduledOp('const', 0, (), 0.5),
                        ScheduledOp('store_state', 5, (0,), None),     # feedback cell
                        ScheduledOp('store', 0x101, (0,), None)], {}, 0x101, 1, {})
        w = assemble(prog)
        self.assertIn((8 << 12) | 0x0FF0, w)    # state write on the 0x0ff0 port
        self.assertIn((8 << 12) | 0x0FE0, w)    # output write on the 0x0fe0 port
        # disasm round-trips the two ports back to distinct ops
        from disasm import disassemble  # noqa: E402
        prims = [o.prim for o in disassemble(w)]
        self.assertIn('store_state', prims)
        self.assertIn('store', prims)

    def test_pack_seal_fuzz(self):
        # Seeded differential fuzz: for many random scheduled Programs, the packed-then-
        # disassembled-then-emulated result must equal the naive emulation. This guards the
        # hoist hazard analysis (and _reg_rw) against future weakening. (Reviewer-derived.)
        import random
        from disasm import run_words  # noqa: E402
        from emu import Emulator  # noqa: E402
        A2 = ['add', 'rsub', 'mul']
        rng = random.Random(20261208)
        checked = packed_seen = ab_seen = 0
        for _ in range(1500):
            nconst = rng.randint(2, 4)
            ops = [ScheduledOp('const', r, (), round(rng.uniform(-0.5, 0.5), 3))
                   for r in range(nconst)]
            live = list(range(nconst))
            for _ in range(rng.randint(2, 6)):
                kind = rng.choice(A2 + ['sum3', 'macd', 'min', 'max'])
                n = 3 if kind in ('sum3', 'macd') else 2
                src = tuple(rng.choice(live) for _ in range(n))
                # The scheduler allocates a dst that is never one of the sources (dst is
                # allocated before the sources are released), so mirror that here: a fused
                # op whose dst aliased a source would clobber it in the copy+fuse lowering.
                free = [r for r in range(7) if r not in src]
                dst = rng.choice(free)
                ops.append(ScheduledOp(kind, dst, src, None))
                if dst not in live:
                    live.append(dst)
            ops.append(ScheduledOp('store', 0, (rng.choice(live),), None))
            prog = Program(ops, {}, 0, max(live) + 1, {})
            try:
                naive = Emulator(prog).samples(3)
                words = assemble(prog, pack=True)
            except ValueError:
                continue                       # RAW overflow or unencodable: skip
            if AA_HEADER in words:
                packed_seen += 1
            if AB_HEADER in words:
                ab_seen += 1
            self.assertEqual(run_words(words, {}, 0, 3), naive)
            checked += 1
        self.assertGreater(packed_seen, 50)    # AA packing was actually exercised
        self.assertGreater(ab_seen, 20)        # AB (A + min/max) packing was exercised too

    def test_select_matches_hw_confirmed_words(self):
        # The lowering reproduces the exact silicon-confirmed reg-move select (fact 3967):
        # cmp r3,r1 | latch | cond 4,1,2 | mov r0<-r5 | mov r0<-r6.
        # select dst=r0, a=r3, b=r1, t=r6, f=r5.
        from asm import _select_words  # noqa: E402
        self.assertEqual(
            _select_words(0, 3, 1, 6, 5),
            [0x1b03, 0xbe09, 0x99b1, 0x0903, 0x7050, 0x0000, 0x2d04, 0x0045, 0x0046, 0x0812])


class TestIndexedMemory(unittest.TestCase):
    def _prefix(self, op, n_regs, n):
        return assemble(Program([op], {}, 0, n_regs, {}))[:n]

    def test_hset_stidx_ldidx_words(self):
        # immediate form: K = floor(0.25*16384) = 0x1000, base 0x4090 for h6
        self.assertEqual(self._prefix(ScheduledOp('hset', 6, (), 0.25), 1, 3), [0x0b03, 0x4090, 0x1000])
        # register form: h6 <- r3
        self.assertEqual(self._prefix(ScheduledOp('hset', 6, (3,), None), 4, 2), [0x0b02, 0x4083])
        # h5 register form uses base 0x4040
        self.assertEqual(self._prefix(ScheduledOp('hset', 5, (0,), None), 1, 2), [0x0b02, 0x4040])
        # stidx store r1 (R=9), ldidx load r2 (R=2); both bank0, Y=0
        self.assertEqual(self._prefix(ScheduledOp('stidx', 0, (1,), None, bank=0, y=0), 2, 2), [0x0c02, 0x9280])
        self.assertEqual(self._prefix(ScheduledOp('ldidx', 2, (), None, bank=0, y=0), 3, 2), [0x0c02, 0x2280])

    def test_memory_ops_not_packed(self):
        # two independent adds pack into one AA packet; the adjacent stidx is NOT swallowed.
        ops = [ScheduledOp('const', 0, (), 0.1), ScheduledOp('const', 1, (), 0.2),
               ScheduledOp('add', 2, (0, 1), None), ScheduledOp('add', 3, (0, 1), None),
               ScheduledOp('stidx', 0, (2,), None, bank=0, y=0)]
        w = assemble(Program(ops, {}, 0, 4, {}), pack=True)
        self.assertIn(AA_HEADER, w)       # the two adds packed
        self.assertIn(0x0c02, w)          # stidx emitted as its own T-class packet

    def test_multibank_indexed_rejected(self):
        # The 0x0c02 transfer encodes no bank field (silicon has one indexed bank, bank0); a
        # program with a non-zero indexed bank must be refused, not silently read bank0.
        ops = [ScheduledOp('ldidx', 0, (), None, bank=1, y=0), ScheduledOp('store', 0, (0,), None)]
        with self.assertRaises(ValueError):
            assemble(Program(ops, {}, 0, 1, {}))

    def test_dsl_two_wavetables_share_bank0(self):
        # The DSL now packs multiple wavetables into bank0 at distinct base offsets, so two of them
        # assemble cleanly (indexed ops all name bank0). Behaviour is covered in test_wavetable.
        from dsl import Builder                 # noqa: E402
        from compiler import compile_graph      # noqa: E402
        b = Builder()
        ph = b.const(0.5)
        b.output(b.wavetable([0.0, 0.25, 0.5, 0.75], ph) + b.wavetable([-1.0, -0.5, 0.0, 0.5], ph))
        prog = compile_graph(b)
        self.assertEqual({op.bank for op in prog.ops if op.prim in ('stidx', 'ldidx')}, {0})
        assemble(prog)      # does not raise

    def test_raw_multi_bank_still_rejected(self):
        # The asm-level guard stays: a hand-built program naming two DIFFERENT indexed banks cannot be
        # encoded (the indexed transfer has no bank field) and is refused rather than miscompiled.
        ops = [ScheduledOp('hset', 6, (), 0.0),
               ScheduledOp('ldidx', 0, (), None, bank=0, y=0),
               ScheduledOp('ldidx', 1, (), None, bank=1, y=0),
               ScheduledOp('store', 0, (0,), None)]
        with self.assertRaises(ValueError):
            assemble(Program(ops, {}, 0, 2, {}, {0: {0: 0}, 1: {0: 0}}, {0: 1, 1: 1}))

    def test_memory_seal_roundtrip(self):
        # register-form hset + stidx/ldidx round-trip: run_words(assemble) == Emulator, bit-exact.
        ops = [ScheduledOp('const', 0, (), 0.25), ScheduledOp('const', 1, (), 0.5),
               ScheduledOp('hset', 6, (0,), None), ScheduledOp('stidx', 0, (1,), None, bank=0, y=0),
               ScheduledOp('ldidx', 2, (), None, bank=0, y=0), ScheduledOp('store', 0, (2,), None)]
        prog = Program(ops, {}, 0, 3, {})
        self.assertEqual(run_words(assemble(prog), {}, 0, 4), Emulator(prog).samples(4))


class TestTransferPacking(unittest.TestCase):
    @staticmethod
    def _nn(w):
        return len([x for x in w if x != 0x0001])

    def _consts(self):
        return [ScheduledOp('const', 0, (), 0.1), ScheduledOp('const', 1, (), 0.4)]

    def test_pack_two_independent_stores_shrinks(self):
        # TTRR (two-transfer) packing is HW-confirmed (measure_slotpack phases E+F) and on by default.
        prog = Program(self._consts() + [ScheduledOp('store', 0, (0,), None),
                                         ScheduledOp('store', 1, (1,), None)], {}, 0, 2, {})
        self.assertLess(self._nn(assemble(prog, pack=True)),
                        self._nn(assemble(prog, pack=False)))
        self.assertIn(0x1e05, assemble(prog, pack=True))

    def test_ttrr_on_by_default(self):
        # TTRR is hardware-confirmed (measure_slotpack phases E+F: both transfers commit to distinct
        # cells, store 0x0fe0 and store_state 0x0ff0 forms) and ON by default: two independent stores
        # fuse into one TTRR packet under pack=True. allow_ttrr=False opts out (two single 0x0c03 packets).
        prog = Program(self._consts() + [ScheduledOp('store', 0, (0,), None),
                                         ScheduledOp('store', 1, (1,), None)], {}, 0, 2, {})
        self.assertIn(0x1e05, assemble(prog, pack=True))
        self.assertNotIn(0x1e05, assemble(prog, pack=True, allow_ttrr=False))

    def test_two_stores_to_same_cell_not_ttrr_packed(self):
        # Intra-packet alias guard: two register-independent stores to the SAME cell must NOT co-pack
        # as TTRR -- on silicon two stores to one cell commit in undefined order. The seal cannot catch
        # this (both sides emulate sequentially and match), so only this test guards it.
        prog = Program(self._consts() + [ScheduledOp('store', 0, (0,), None),
                                         ScheduledOp('store', 0, (1,), None)], {}, 0, 2, {})
        self.assertNotIn(0x1e05, assemble(prog, pack=True))

    def test_load_encodes_on_data_port(self):
        # `load` is a memory read on the DATA port 0x0fe0 (pairs with `store`), distinct from load_state
        # (state port 0x0ff0). Single-transfer packet: [0x0c03, (dst<<12)|0x0fe0, 0xa000|cell].
        prog = Program([ScheduledOp('load', 2, (), None, cell=0x123)], {}, 0, 3, {})
        self.assertEqual([w for w in assemble(prog, pack=False) if w != 0x0001],
                         [0x0c03, (2 << 12) | 0x0fe0, 0xa000 | 0x123])

    def test_load_reads_what_store_wrote(self):
        # store 0.375 to a cell, read it back with `load`, store to the out cell (0). Seal holds.
        ops = [ScheduledOp('const', 0, (), 0.375), ScheduledOp('store', 0x50, (0,), None),
               ScheduledOp('load', 1, (), None, cell=0x50), ScheduledOp('store', 0, (1,), None)]
        prog = Program(ops, {}, 0, 2, {})
        self.assertEqual(run_words(assemble(prog, pack=True), {}, 0, 1), Emulator(prog).samples(1))
        self.assertAlmostEqual(Emulator(prog).samples(1)[0], 0.375, places=5)

    def test_two_independent_loads_pack_ttrr(self):
        # Two memory loads of distinct cells are register- and alias-independent -> they co-pack as TTRR.
        ops = [ScheduledOp('load', 0, (), None, cell=0x10), ScheduledOp('load', 1, (), None, cell=0x20),
               ScheduledOp('store', 0, (0,), None)]
        prog = Program(ops, {}, 0, 2, {0x10: 0.2, 0x20: 0.7})
        self.assertIn(0x1e05, assemble(prog, pack=True))
        self.assertEqual(run_words(assemble(prog, pack=True), {0x10: 0.2, 0x20: 0.7}, 0, 1),
                         Emulator(prog).samples(1))

    def test_pack_seal_transfers(self):
        ops = self._consts() + [
            ScheduledOp('store_state', 5, (0,), None), ScheduledOp('store', 6, (1,), None),
            ScheduledOp('load_state', 2, (), None, cell=5),
            ScheduledOp('load_state', 3, (), None, cell=7),
            ScheduledOp('add', 4, (0, 1), None),
            ScheduledOp('store', 0, (4,), None), ScheduledOp('store', 1, (3,), None)]
        prog = Program(ops, {}, 0, 5, {7: 0.25})
        packed = assemble(prog, pack=True)
        self.assertLess(self._nn(packed), self._nn(assemble(prog)))
        self.assertTrue(0x1e05 in packed or 0x1804 in packed)   # packing really happened
        self.assertEqual(run_words(packed, {7: 0.25}, 0, 3), Emulator(prog).samples(3))

    def test_dependent_store_load_not_packed(self):
        ops = self._consts() + [ScheduledOp('store_state', 9, (0,), None),
                                ScheduledOp('load_state', 2, (), None, cell=9),
                                ScheduledOp('store', 0, (2,), None)]
        w = assemble(Program(ops, {}, 0, 3, {}), pack=True)
        self.assertNotIn(0x1e05, w)
        self.assertNotIn(0x1804, w)

    def test_indexed_op_never_slot_packed(self):
        ops = [ScheduledOp('const', 0, (), 0.25), ScheduledOp('hset', 6, (0,), None),
               ScheduledOp('ldidx', 1, (), None, bank=0, y=0),
               ScheduledOp('const', 2, (), 0.5),
               ScheduledOp('store', 3, (2,), None), ScheduledOp('store', 0, (2,), None)]
        w = assemble(Program(ops, {}, 0, 3, {}), pack=True, allow_ttrr=True)
        self.assertIn(0x0c02, w)          # ldidx kept as indexed mode packet
        self.assertIn(0x1e05, w)          # the two stores pack (TTRR opted in)
        self.assertEqual(w.count(0x0c02), 1)

    def test_pack_off_is_byte_identical(self):
        ops = self._consts() + [ScheduledOp('add', 2, (0, 1), None),
                                ScheduledOp('store', 0, (2,), None), ScheduledOp('store', 1, (0,), None)]
        prog = Program(ops, {}, 0, 3, {})
        self.assertEqual(assemble(prog, pack=False), assemble(prog))
        self.assertNotIn(0x1e05, assemble(prog))

    def test_at_fuses_a_op_and_store_and_seals(self):
        ops = self._consts() + [ScheduledOp('add', 2, (0, 1), None),
                                ScheduledOp('store', 1, (0,), None),
                                ScheduledOp('store', 0, (2,), None)]
        prog = Program(ops, {}, 0, 3, {})
        packed = assemble(prog, pack=True)
        self.assertIn(0x1804, packed)
        self.assertEqual(run_words(packed, {}, 0, 2), Emulator(prog).samples(2))

    def test_b_op_not_fused_as_at_alu(self):
        for p in ('min', 'max'):
            ops = self._consts() + [ScheduledOp(p, 2, (0, 1), None),
                                    ScheduledOp('store', 1, (0,), None)]
            w = assemble(Program(ops, {}, 0, 3, {}), pack=True)
            self.assertNotIn(0x1804, w)


    def test_load_not_hoisted_across_same_cell_store(self):
        # add r2; store_state C <- r2 (RAW on the add, so it cannot pair); load_state r3 <- C
        # WOULD pair with the add as an AT packet by hoisting past the store -- only the
        # memory-hoist guard forbids it (registers alone allow it).
        ops = [ScheduledOp('const', 0, (), 0.1), ScheduledOp('const', 1, (), 0.2),
               ScheduledOp('add', 2, (0, 1), None),
               ScheduledOp('store_state', 5, (2,), None),
               ScheduledOp('load_state', 3, (), None, cell=5),
               ScheduledOp('store', 0, (3,), None)]
        prog = Program(ops, {}, 0, 4, {5: 0.3})
        packed = assemble(prog, pack=True)
        want = Emulator(prog).samples(4)
        self.assertEqual(run_words(packed, {5: 0.3}, 0, 4), want)
        self.assertEqual(run_words(assemble(prog, pack=False), {5: 0.3}, 0, 4), want)

    def test_seeded_fuzz_transfer_pack_seal(self):
        import random
        rng = random.Random(8675309)
        init = {1: 0.1, 2: -0.2, 3: 0.3}
        packed_count = 0
        for _ in range(500):
            ops = [ScheduledOp('const', r, (), 0.05 * (r + 1)) for r in range(6)]
            for _ in range(rng.randint(4, 10)):
                k = rng.choice(('store', 'store_state', 'load_state', 'add', 'mul', 'min'))
                if k == 'load_state':
                    ops.append(ScheduledOp(k, rng.randrange(6), (), None, cell=rng.randint(1, 3)))
                elif k in ('store', 'store_state'):
                    ops.append(ScheduledOp(k, rng.randint(1, 3), (rng.randrange(6),), None))
                else:
                    ops.append(ScheduledOp(k, rng.randrange(6), (rng.randrange(6), rng.randrange(6)), None))
            base = Program(ops, {}, 0, 6, init)
            packed = assemble(base, pack=True)
            if 0x1e05 in packed or 0x1804 in packed:
                packed_count += 1
            for c in (0, 1, 2, 3):
                prog = Program(ops, {}, c, 6, init)
                self.assertEqual(run_words(packed, init, c, 3), Emulator(prog).samples(3))
        self.assertGreater(packed_count, 100)


class TestImmediatePacking(unittest.TestCase):
    @staticmethod
    def _nn(w):
        return len([x for x in w if x != 0x0001])

    def _prog(self):
        ops = [ScheduledOp('const', 0, (), 0.1), ScheduledOp('const', 1, (), 0.4),
               ScheduledOp('add', 2, (0, 1), None),
               ScheduledOp('const', 3, (), -0.3),
               ScheduledOp('add', 4, (2, 3), None),
               ScheduledOp('store', 0, (4,), None)]
        return Program(ops, {}, 0, 5, {})

    def test_pack_const_with_alu_shrinks(self):
        prog = self._prog()
        self.assertLess(self._nn(assemble(prog, pack=True)), self._nn(assemble(prog, pack=False)))

    def test_pack_imm_seal(self):
        prog = self._prog()
        packed = assemble(prog, pack=True)
        self.assertIn(0x1505, packed)
        self.assertEqual(run_words(packed, {}, 0, 4), Emulator(prog).samples(4))

    def test_pack_imm_independent_nonadjacent_seal(self):
        ops = [ScheduledOp('const', 0, (), 0.25), ScheduledOp('const', 1, (), 0.5),
               ScheduledOp('add', 2, (0, 1), None), ScheduledOp('const', 3, (), 0.125),
               ScheduledOp('store', 0, (2,), None), ScheduledOp('store', 1, (3,), None)]
        prog = Program(ops, {}, 0, 4, {})
        packed = assemble(prog, pack=True)
        self.assertIn(0x1505, packed)
        self.assertEqual(run_words(packed, {}, 0, 3), Emulator(prog).samples(3))

    def test_pack_imm_dependent_not_packed(self):
        ops = [ScheduledOp('const', 0, (), 0.1), ScheduledOp('add', 1, (0, 0), None),
               ScheduledOp('store', 0, (1,), None)]
        w = assemble(Program(ops, {}, 0, 2, {}), pack=True)
        self.assertNotIn(0x1505, w)

    def test_pack_off_is_byte_identical(self):
        prog = self._prog()
        self.assertEqual(assemble(prog, pack=False), assemble(prog))

    # Fallback: a const's 32-bit immediate always fits an empty 2-slot array, so the
    # SlotError fallback is unreachable for const+A; _imm_packet returns None only on overlay
    # failure and the pass then emits separate packets.
    def test_imm_packet_fallback_path(self):
        import asm
        orig = asm.imm_bits_from_raw
        asm.imm_bits_from_raw = lambda r, n: (1 << n)    # does not fit -> SlotError
        try:
            prog = self._prog()
            w = asm.assemble(prog, pack=True)
            self.assertNotIn(0x1505, w)
            self.assertEqual(run_words(w, {}, 0, 3), Emulator(prog).samples(3))
        finally:
            asm.imm_bits_from_raw = orig


if __name__ == '__main__':
    unittest.main()
