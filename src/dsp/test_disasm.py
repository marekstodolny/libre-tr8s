# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm import assemble  # noqa: E402
from disasm import disassemble, run_words  # noqa: E402
from emu import Emulator  # noqa: E402
from schedule import schedule, Program, ScheduledOp  # noqa: E402
from asm import AA_HEADER  # noqa: E402
from test_util import build_test_mixer_graph, build_test_phasor_graph  # noqa: E402
from raw import raw32, unraw32  # noqa: E402


class TestDisasm(unittest.TestCase):
    def one(self, words):
        ops = disassemble(words)
        self.assertEqual(len(ops), 1)
        return ops[0]

    def test_const(self):
        r = raw32(0.25)
        op = self.one([0x0904, 0x0070, r >> 16, r & 0xFFFF])
        self.assertEqual((op.prim, op.dst, op.src), ("const", 0, ()))
        self.assertEqual(op.imm, 0.25)
        self.assertEqual(op.imm, unraw32(r))

    def test_add(self):
        op = self.one([0x0902, 0x2C01])
        self.assertEqual((op.prim, op.dst, op.src), ("add", 2, (0, 1)))

    def test_add_nonzero_x(self):
        # Pins the X-field extraction (core>>6)&7 with a nonzero first operand:
        # (3<<12)|0xc00|(5<<6)|1 == 0x3d41 -> add r3 = r5 + r1. A wrong shift
        # (>>5 or >>7) would decode src (2, 1) and fail here.
        op = self.one([0x0902, 0x3D41])
        self.assertEqual((op.prim, op.dst, op.src), ("add", 3, (5, 1)))

    def test_copy(self):
        op = self.one([0x0902, 0x2041])
        self.assertEqual((op.prim, op.dst, op.src), ("copy", 2, (1,)))

    def test_wrap(self):
        op = self.one([0x0a02, 0xdee5])
        self.assertEqual((op.prim, op.dst, op.src), ("wrap", 5, (5,)))

    def test_mul(self):
        op = self.one([0x0902, (2 << 12) | 0x0400 | (0 << 6) | 1])
        self.assertEqual((op.prim, op.dst, op.src), ("mul", 2, (0, 1)))

    def test_tri(self):
        op = self.one([0x0a02, ((8 + 5) << 12) | 0x0ee0 | (8 | 5)])
        self.assertEqual((op.prim, op.dst, op.src), ("tri", 5, (5,)))

    def test_rsub(self):
        op = self.one([0x0902, (2 << 12) | 0x0e00 | (0 << 6) | 1])
        self.assertEqual((op.prim, op.dst, op.src), ("rsub", 2, (0, 1)))

    def test_min(self):
        op = self.one([0x0a02, ((8 + 2) << 12) | 0x0000 | (0 << 6) | 1])
        self.assertEqual((op.prim, op.dst, op.src), ("min", 2, (0, 1)))

    def test_max(self):
        op = self.one([0x0a02, ((8 + 2) << 12) | 0x0400 | (0 << 6) | 1])
        self.assertEqual((op.prim, op.dst, op.src), ("max", 2, (0, 1)))

    def test_abs(self):
        op = self.one([0x0a02, ((8 + 5) << 12) | 0x0ed0 | 5])
        self.assertEqual((op.prim, op.dst, op.src), ("abs", 5, (5,)))

    def test_clamp(self):
        op = self.one([0x0a02, ((8 + 3) << 12) | 0x0ed0 | (8 | 3)])
        self.assertEqual((op.prim, op.dst, op.src), ("clamp", 3, (3,)))

    def test_macd_inplace(self):
        op = self.one([0x0902, (2 << 12) | 0x0600 | (0 << 6) | 1])
        self.assertEqual((op.prim, op.dst, op.src), ("macd", 2, (0, 1, 2)))

    def test_fmad_inplace(self):
        op = self.one([0x0902, (2 << 12) | 0x0800 | (0 << 6) | 1])
        self.assertEqual((op.prim, op.dst, op.src), ("fmad", 2, (0, 2, 1)))

    def test_fmsd_inplace(self):
        op = self.one([0x0902, (2 << 12) | 0x0a00 | (0 << 6) | 1])
        self.assertEqual((op.prim, op.dst, op.src), ("fmsd", 2, (0, 2, 1)))

    def test_sum3(self):
        op = self.one([0x0902, ((8 + 3) << 12) | (2 << 9) | (0 << 6) | 1])
        self.assertEqual((op.prim, op.dst, op.src), ("sum3", 3, (0, 1, 2)))

    def test_cmac(self):
        # M-class packet [0x0803, w1, w2]: w1=D,op1=4,X,Y ; w2=Z,C. src order (x,y,c,z).
        w1 = (6 << 12) | 0x0800 | (2 << 6) | 3   # D=6, op1=4, X=2, Y=3
        w2 = (5 << 12) | (0 << 6)                 # Z=5, C=0
        op = self.one([0x0803, w1, w2])
        self.assertEqual((op.prim, op.dst, op.src), ("cmac", 6, (2, 3, 0, 5)))

    def test_seal_cmac(self):
        # Coefficient MAC through the whole chain. DISTINCT operands pin the cross-operand order
        # independently in asm.py: x*y + c*z = 6.125, whereas an x<->c (or y<->z) swap in the
        # encoder would give 0.5*3 + 2*0.25 = 2.0 and fail the value assert. (Within-product and
        # whole-pair swaps are commutative, so they are not order bugs.) The fused semantics are
        # pinned separately in test_primitives.test_cmac_fused.
        from ir import Graph  # noqa: E402
        g = Graph()
        g.output(g.cmac(g.const(2.0), g.const(3.0), g.const(0.5), g.const(0.25)))
        prog = schedule(g)
        got = run_words(assemble(prog), prog.init, prog.out_cell, 2)
        self.assertEqual(got, Emulator(prog).samples(2))
        self.assertEqual(got[0], 6.125)   # x*y + c*z = 6 + 0.125

    def test_aa_packet(self):
        # AA packet [0x1503, a0, a1]: two independent A-class ops, position order preserved.
        a0 = (3 << 12) | 0xC00 | (1 << 6) | 2    # add r3 = r1 + r2
        a1 = (4 << 12) | 0x400 | (0 << 6) | 1    # mul r4 = r0 * r1
        ops = disassemble([0x1503, a0, a1])
        self.assertEqual(len(ops), 2)
        self.assertEqual((ops[0].prim, ops[0].dst, ops[0].src), ("add", 3, (1, 2)))
        self.assertEqual((ops[1].prim, ops[1].dst, ops[1].src), ("mul", 4, (0, 1)))

    def test_seal_packed_aa(self):
        # Two independent, ADJACENT A-class ops: pack=True folds them into one AA
        # packet; the independent disassemble + emulate must still match the direct
        # (unpacked) emulator -- proving packing changes density, not semantics.
        # BOTH packed results feed the output (r4 = r2 + r3), so a disasm bug that
        # dropped or miscoded the SECOND slot (r3) would change got[0] and fail here.
        ops = [ScheduledOp('const', 0, (), 0.5),
               ScheduledOp('const', 1, (), 0.25),
               ScheduledOp('add', 2, (0, 1), None),    # r2 = 0.75   (slot 0)
               ScheduledOp('mul', 3, (0, 1), None),    # r3 = 0.125  (slot 1 -- independent)
               ScheduledOp('add', 4, (2, 3), None),    # r4 = 0.875  (reads both; separate packet)
               ScheduledOp('store', 0x100, (4,), None)]
        prog = Program(ops=ops, state_cells={}, out_cell=0x100, n_regs=5, init={})
        packed = assemble(prog, pack=True)
        # The AA packet sits right after the two 4-word const packets: index 8.
        self.assertEqual(packed[8], AA_HEADER)
        got = run_words(packed, prog.init, prog.out_cell, 2)
        self.assertEqual(got, Emulator(prog).samples(2))
        self.assertEqual(got[0], 0.875)               # 0.75 + 0.125, both slots observed

    def test_newton_decode(self):
        # op0 X2 -> newton; src = (D, D+1, Y). [0x0902, 0x0084] -> newton r0, (0,1,4).
        op = self.one([0x0902, 0x0084])
        self.assertEqual((op.prim, op.dst, op.src), ("newton", 0, (0, 1, 4)))

    def test_copy_still_decodes_op0_x1(self):
        # The op0 X-dispatch must keep decoding A.mov.r (X=1) as copy.
        op = self.one([0x0902, 0x2041])          # copy r2 <- r1 (X=1)
        self.assertEqual((op.prim, op.dst, op.src), ("copy", 2, (1,)))

    def test_op0_unknown_x_raises(self):
        # op0 with an X the toolchain does not emit (X=3) is rejected, not silently decoded.
        with self.assertRaises(ValueError):
            disassemble([0x0902, (0 << 12) | (3 << 6)])   # op0, X=3

    def test_newton_decode_high_d(self):
        # D=6, D+1=7, Y=4 -> core 0x6084.
        op = self.one([0x0902, 0x6084])
        self.assertEqual((op.prim, op.dst, op.src), ("newton", 6, (6, 7, 4)))

    def test_seal_newton(self):
        # Full round-trip of the multi-output newton op: assemble -> independent disassemble ->
        # emulate must match the direct emulator. r0=2,r1=3,r4=5 ; store r(D+1) = 2 - b*c = -13.
        ops = [ScheduledOp('const', 0, (), 2.0), ScheduledOp('const', 1, (), 3.0),
               ScheduledOp('const', 4, (), 5.0), ScheduledOp('newton', 0, (0, 1, 4), None),
               ScheduledOp('store', 0x100, (1,), None)]
        prog = Program(ops, {}, 0x100, 5, {})
        got = run_words(assemble(prog), prog.init, prog.out_cell, 2)
        self.assertEqual(got, Emulator(prog).samples(2))
        self.assertEqual(got[0], -13.0)

    def test_load_state(self):
        op = self.one([0x0c03, 0x0ff0, 0xa100])
        self.assertEqual((op.prim, op.dst, op.cell), ("load_state", 0, 0x100))

    def test_store(self):
        op = self.one([0x0c03, 0x8fe0, 0xa101])
        self.assertEqual((op.prim, op.dst, op.src), ("store", 0x101, (0,)))

    def test_nop_padding_skipped(self):
        core = [0x0902, 0x2C01]
        plain = disassemble(core)
        padded = disassemble([0x0001] + core + [0x0001] + core + [0x0001])
        self.assertEqual(padded, plain + plain)

    def test_unknown_header(self):
        with self.assertRaises(ValueError):
            disassemble([0x0d02, 0x0000])      # 0x0d02 is not a defined packet header

    def test_unknown_alu_op(self):
        with self.assertRaises(ValueError):
            disassemble([0x0902, 0x0200])

    def test_seal_phasor(self):
        prog = schedule(build_test_phasor_graph())
        got = run_words(assemble(prog), prog.init, prog.out_cell, 6)
        self.assertEqual(got, Emulator(prog).samples(6))

    def test_seal_mixer(self):
        prog = schedule(build_test_mixer_graph())
        got = run_words(assemble(prog), prog.init, prog.out_cell, 6)
        self.assertEqual(got, Emulator(prog).samples(6))

    def test_seal_wave1_ops(self):
        # assemble -> independent disassemble -> emulate == direct emulate, for a
        # graph exercising every Wave-1 op (rsub, min, max, abs, clamp). abs and
        # clamp are driven with a NEGATIVE / OUT-OF-RANGE value so neither is a
        # pass-through no-op on this data.
        from ir import Graph  # noqa: E402
        g = Graph()
        a, b = g.const(0.75), g.const(0.25)
        d = g.rsub(g.max(a, b), g.min(a, b))   # min - max = 0.25 - 0.75 = -0.5 (negative)
        g.output(g.clamp(g.abs(d)))            # abs(-0.5)=0.5 ; clamp passes 0.5
        prog = schedule(g)
        got = run_words(assemble(prog), prog.init, prog.out_cell, 3)
        self.assertEqual(got, Emulator(prog).samples(3))
        self.assertEqual(got[0], 0.5)

    def test_seal_clamp_saturates(self):
        # clamp an out-of-range value: proves clamp is not identity in the seal.
        from ir import Graph  # noqa: E402
        g = Graph()
        g.output(g.clamp(g.rsub(g.const(1.0), g.const(-0.5))))  # clamp(-0.5 - 1.0 = -1.5) = -1.0
        prog = schedule(g)
        got = run_words(assemble(prog), prog.init, prog.out_cell, 2)
        self.assertEqual(got, Emulator(prog).samples(2))
        self.assertEqual(got[0], -1.0)

    def test_seal_min_max_negative(self):
        from ir import Graph  # noqa: E402
        g = Graph()
        g.output(g.rsub(g.min(g.const(-0.5), g.const(0.25)),
                        g.max(g.const(-0.5), g.const(0.25))))   # max - min = 0.25 - (-0.5) = 0.75
        prog = schedule(g)
        got = run_words(assemble(prog), prog.init, prog.out_cell, 2)
        self.assertEqual(got, Emulator(prog).samples(2))
        self.assertEqual(got[0], 0.75)

    def test_seal_fmad(self):
        # Asymmetric operands pin the x/d/y ordering of the fmaD lowering.
        from ir import Graph  # noqa: E402
        g = Graph()
        g.output(g.fmad(g.const(0.9), g.const(0.2), g.const(-0.6)))  # 0.9*0.2 + (-0.6)
        prog = schedule(g)
        self.assertEqual(run_words(assemble(prog), prog.init, prog.out_cell, 2),
                         Emulator(prog).samples(2))

    def test_seal_fmsd(self):
        from ir import Graph  # noqa: E402
        g = Graph()
        g.output(g.fmsd(g.const(0.9), g.const(0.2), g.const(-0.6)))  # -0.9*0.2 + (-0.6)
        prog = schedule(g)
        self.assertEqual(run_words(assemble(prog), prog.init, prog.out_cell, 2),
                         Emulator(prog).samples(2))

    def test_seal_wave2_fused(self):
        # Fused ops lower to copy-accumulator + in-place packet; the seal must still
        # hold against the direct 3-input emulator op.
        from ir import Graph  # noqa: E402
        g = Graph()
        x, y, d = g.const(0.9), g.const(0.2), g.const(-0.6)   # asymmetric: pins x/y order
        g.output(g.macd(x, y, d))
        prog = schedule(g)
        got = run_words(assemble(prog), prog.init, prog.out_cell, 3)
        self.assertEqual(got, Emulator(prog).samples(3))

    def test_seal_sum3(self):
        from ir import Graph  # noqa: E402
        g = Graph()
        g.output(g.sum3(g.const(0.2), g.const(0.2), g.const(0.2)))
        prog = schedule(g)
        got = run_words(assemble(prog), prog.init, prog.out_cell, 2)
        self.assertEqual(got, Emulator(prog).samples(2))

    def test_select_decode(self):
        # The lowered cmp+latch+cond word sequence decodes back to exactly one select op.
        from asm import _select_words  # noqa: E402
        words = _select_words(4, 0, 1, 2, 3)   # dst=4, a=0,b=1,t=2,f=3
        ops = disassemble(words)
        self.assertEqual(len(ops), 1)
        self.assertEqual((ops[0].prim, ops[0].dst, ops[0].src), ("select", 4, (0, 1, 2, 3)))

    def test_select_decode_high_regs(self):
        # Exercises the (ra & 4) bit in cmp_core and rb >= 4: a=r5, b=r4.
        from asm import _select_words  # noqa: E402
        words = _select_words(6, 5, 4, 3, 2)   # dst=6, a=5, b=4, t=3, f=2
        ops = disassemble(words)
        self.assertEqual((ops[0].prim, ops[0].dst, ops[0].src), ("select", 6, (5, 4, 3, 2)))

    def test_select_decode_rejects_bad_condword(self):
        # A 0x1b03 stream whose cond packet is not the !Z select condword is rejected,
        # not silently decoded as a bogus select.
        from asm import _select_words  # noqa: E402
        words = _select_words(4, 0, 1, 2, 3)
        words[9] = 0x0000                      # clobber the condword
        with self.assertRaises(ValueError):
            disassemble(words)

    def test_select_decode_rejects_bad_cond_header(self):
        from asm import _select_words  # noqa: E402
        words = _select_words(4, 0, 1, 2, 3)
        words[6] = 0x0902                      # cond header is no longer 0x2d04
        with self.assertRaises(ValueError):
            disassemble(words)

    def test_seal_select(self):
        # Full graph: (5 != 3) ? 0.75 : 0.25. assemble -> independent disassemble -> emulate
        # must match the direct emulator, and resolve to the true branch.
        from ir import Graph  # noqa: E402
        g = Graph()
        g.output(g.select(g.const(5.0), g.const(3.0), g.const(0.75), g.const(0.25)))
        prog = schedule(g)
        got = run_words(assemble(prog), prog.init, prog.out_cell, 2)
        self.assertEqual(got, Emulator(prog).samples(2))
        self.assertEqual(got[0], 0.75)

    def test_seal_select_false_branch(self):
        from ir import Graph  # noqa: E402
        g = Graph()
        g.output(g.select(g.const(3.0), g.const(3.0), g.const(0.75), g.const(0.25)))
        prog = schedule(g)
        got = run_words(assemble(prog), prog.init, prog.out_cell, 2)
        self.assertEqual(got, Emulator(prog).samples(2))
        self.assertEqual(got[0], 0.25)   # 3 == 3 -> f

    def test_seal_phasor_packed(self):
        # The full phasor graph assembled WITH packing must still round-trip to the
        # same samples as the direct emulator (any packed pairs are independent).
        prog = schedule(build_test_phasor_graph())
        got = run_words(assemble(prog, pack=True), prog.init, prog.out_cell, 6)
        self.assertEqual(got, Emulator(prog).samples(6))

    def test_seal_mixer_packed(self):
        prog = schedule(build_test_mixer_graph())
        got = run_words(assemble(prog, pack=True), prog.init, prog.out_cell, 6)
        self.assertEqual(got, Emulator(prog).samples(6))

    def test_run_words_zero_ticks(self):
        prog = schedule(build_test_phasor_graph())
        self.assertEqual(run_words(assemble(prog), prog.init, prog.out_cell, 0), [])


    def test_disasm_ttrr_two_stores_match_single(self):
        a = disassemble([0x0c03, (9 << 12) | 0x0fe0, 0xa000 | 0x123])
        b = disassemble([0x0c03, (10 << 12) | 0x0ff0, 0xa000 | 0x045])
        ops = disassemble([0x1e05, (9 << 12) | 0x0fe0, (10 << 12) | 0x0ff2,
                           0xa000 | 0x123, 0xa000 | 0x045])
        self.assertEqual(ops, a + b)
        self.assertEqual([o.prim for o in ops], ["store", "store_state"])

    def test_disasm_ttrr_load_and_store(self):
        l = disassemble([0x0c03, (3 << 12) | 0x0ff0, 0xa000 | 0x010])
        s = disassemble([0x0c03, (8 + 2 << 12) | 0x0fe0, 0xa000 | 0x020])
        ops = disassemble([0x1e05, (3 << 12) | 0x0ff0, (10 << 12) | 0x0fe2,
                           0xa000 | 0x010, 0xa000 | 0x020])
        self.assertEqual(ops, l + s)

    def test_disasm_ttrr_sister_structure(self):
        # First transfer 0x0fe0 is a DATA-port load (the corpus `ld` stereo-input read) -> prim "load";
        # the data port (0x0fe0) distinguishes it from a state-port load_state (0x0ff0).
        ops = disassemble([0x1e05, 0x0fe0, 0x9fe2, 0x0400, 0x0401])
        self.assertEqual(len(ops), 2)
        self.assertEqual((ops[0].prim, ops[0].dst, ops[0].cell), ("load", 0, 0x400))
        self.assertEqual((ops[1].prim, ops[1].dst, ops[1].src), ("store", 0x401, (1,)))

    def test_disasm_load_vs_load_state_by_port(self):
        # A load transfer decodes by port: 0x0fe0 -> "load" (data/memory), 0x0ff0 -> "load_state" (state).
        ld = disassemble([0x0c03, (2 << 12) | 0x0fe0, 0xa000 | 0x011])
        lds = disassemble([0x0c03, (2 << 12) | 0x0ff0, 0xa000 | 0x011])
        self.assertEqual((ld[0].prim, ld[0].dst, ld[0].cell), ("load", 2, 0x011))
        self.assertEqual((lds[0].prim, lds[0].dst, lds[0].cell), ("load_state", 2, 0x011))

    def test_disasm_at_alu_plus_store(self):
        alu = disassemble([0x0902, 0x2C01])
        st = disassemble([0x0c03, (10 << 12) | 0x0fe0, 0xa000 | 0x0ab])
        ops = disassemble([0x1804, 0x2C01, (10 << 12) | 0x0fe0, 0xa000 | 0x0ab])
        self.assertEqual(ops, alu + st)

    def test_disasm_at_followed_by_next_packet(self):
        ops = disassemble([0x1804, 0x2C01, (10 << 12) | 0x0fe0, 0xa000 | 0x0ab,
                           0x0902, 0x2C01])
        self.assertEqual([o.prim for o in ops], ["add", "store", "add"])

    def test_disasm_odd_y_deterministic(self):
        # An odd Y has no slot: rejected, never silently misdecoded.
        for _ in range(2):
            with self.assertRaises(ValueError):
                disassemble([0x1e05, (9 << 12) | 0x0fe1, (10 << 12) | 0x0fe2,
                             0xa000 | 1, 0xa000 | 2])

    def test_disasm_slot_out_of_range_rejected(self):
        with self.assertRaises(ValueError):
            disassemble([0x1804, 0x2C01, (10 << 12) | 0x0fe2, 0xa000 | 1])

    def test_decode_memory_ops(self):
        self.assertEqual(disassemble([0x0b03, 0x4090, 0x1000])[0],
                         ScheduledOp("hset", 6, (), 0.25))
        self.assertEqual(disassemble([0x0b02, 0x4083])[0],
                         ScheduledOp("hset", 6, (3,), None))
        self.assertEqual(disassemble([0x0b02, 0x4040])[0],
                         ScheduledOp("hset", 5, (0,), None))
        self.assertEqual(disassemble([0x0c02, 0x9280])[0],
                         ScheduledOp("stidx", 0, (1,), None, bank=0, y=0))
        self.assertEqual(disassemble([0x0c02, 0x2280])[0],
                         ScheduledOp("ldidx", 2, (), None, bank=0, y=0))

    def test_disasm_const_single_still_works(self):
        op = self.one([0x0904, 0x1430, 0x2800, 0x0000])
        self.assertEqual((op.prim, op.dst, op.src), ("const", 1, ()))
        self.assertEqual(op.imm, unraw32(0x28000000))

    def test_disasm_aa_const_plus_a(self):
        movi, a_core = (3 << 12) | 0x0070, 0x6000 | (6 << 9) | (1 << 6) | 2   # const r3 ; add r6 = r1 + r2
        ops = disassemble([0x1505, movi, a_core, 0x2800, 0x0000])
        want = disassemble([0x0904, movi, 0x2800, 0x0000]) + disassemble([0x0902, a_core])
        self.assertEqual(ops, want)
        self.assertEqual([o.prim for o in ops], ["const", "add"])

    def test_disasm_aa_imm16_and_imm24(self):
        a_core = 0x6000 | (6 << 9) | (1 << 6) | 2
        # imm16 (mY=1, Y=0): top 16 bits only
        ops = disassemble([0x1505, 0x2050, a_core, 0x2800, 0x0000])
        self.assertEqual(ops[0].imm, unraw32(0x28000000))
        # imm24 (mY=2, Y=1): bytes 1..3 of the stream, value in the top 24 bits
        ops = disassemble([0x1505, 0x2061, a_core, 0xff28, 0x0000])
        self.assertEqual((ops[0].prim, ops[0].dst), ("const", 2))
        self.assertEqual(ops[0].imm, unraw32(0x28000000))
        # imm16 at byte 2 reads the second slot word
        ops = disassemble([0x1505, 0x2052, a_core, 0x0000, 0x2800])
        self.assertEqual(ops[0].imm, unraw32(0x28000000))

    def test_disasm_aa_imm_overrun_rejected(self):
        with self.assertRaises(ValueError):
            disassemble([0x1505, 0x2073, 0x6000, 0x2800, 0x0000])   # imm32 at byte 3


if __name__ == "__main__":
    unittest.main()
