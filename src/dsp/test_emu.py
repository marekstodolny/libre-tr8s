# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emu import Emulator  # noqa: E402
from primitives import PRIMS  # noqa: E402
from raw import raw32, unraw32  # noqa: E402
from schedule import Program, ScheduledOp, schedule  # noqa: E402
from test_util import build_test_phasor_graph  # noqa: E402


class TestEmu(unittest.TestCase):
    def test_phasor_ramp_and_init(self):
        prog = schedule(build_test_phasor_graph())
        emu = Emulator(prog)
        got = emu.samples(6)
        p, ref = raw32(0.0), []
        for _ in range(6):
            p = PRIMS['wrap'].semantic([PRIMS['add'].semantic([p, raw32(0.25)])])
            ref.append(unraw32(p))
        self.assertEqual(got, ref)

    def test_copy_op_moves_register(self):
        ops = [
            ScheduledOp('const', 0, (), 0.25),
            ScheduledOp('copy', 1, (0,), None),
            ScheduledOp('store', 0, (1,), None),
        ]
        prog = Program(ops, {}, 0, 2, {})
        self.assertEqual(Emulator(prog).run(1), [raw32(0.25)])

    def test_newton_three_outputs(self):
        # A.newton writes three registers from the pre-op values (HW-confirmed, fact 3969):
        # rD := a*b, rY := b*c, r(D+1) := 2 - b*c. With r0=2, r1=3, r4=5 -> 6, -13, 15.
        ops = [
            ScheduledOp('const', 0, (), 2.0),
            ScheduledOp('const', 1, (), 3.0),
            ScheduledOp('const', 4, (), 5.0),
            ScheduledOp('newton', 0, (0, 1, 4), None),   # D=0, D+1=1, Y=4
        ]
        emu = Emulator(Program(ops, {}, 0, 5, {}))
        emu.samples(1)
        self.assertEqual(emu.regs[0], raw32(6.0))     # a*b
        self.assertEqual(emu.regs[1], raw32(-13.0))   # 2 - b*c
        self.assertEqual(emu.regs[4], raw32(15.0))    # b*c

    def test_newton_write_order_hazard(self):
        # rY := b*c is written, and r(D+1) := 2 - b*c must use the CAPTURED product, not re-read
        # the freshly-written rY. A bug computing r(D+1) from the new rY would give 2 - b*(b*c)
        # = 2 - 3*15 = -43 here, not -13. r0=2, r1=3, r4=5, D=0.
        ops = [ScheduledOp('const', 0, (), 2.0), ScheduledOp('const', 1, (), 3.0),
               ScheduledOp('const', 4, (), 5.0), ScheduledOp('newton', 0, (0, 1, 4), None)]
        emu = Emulator(Program(ops, {}, 0, 5, {}))
        emu.samples(1)
        self.assertEqual(emu.regs[1], raw32(-13.0))   # 2 - b*c, NOT 2 - b*(b*c)

    def test_zero_ticks(self):
        self.assertEqual(Emulator(schedule(build_test_phasor_graph())).samples(0), [])

    # --- runtime-indexed memory: hset / stidx / ldidx -----------------------------------------
    def _roundtrip(self, phase, y=0, bank=0, bank_sizes=None, banks=None):
        """store r0 at bank[floor(h6*16384)+y], load into r1, emit r1. Returns (out, emu)."""
        ops = [ScheduledOp('const', 0, (), 0.5),
               ScheduledOp('hset', 6, (), phase),
               ScheduledOp('stidx', 0, (0,), None, bank=bank, y=y),
               ScheduledOp('ldidx', 1, (), None, bank=bank, y=y),
               ScheduledOp('store', 0, (1,), None)]
        prog = Program(ops, {}, 0, 2, {}, banks or {}, bank_sizes or {})
        emu = Emulator(prog)
        return emu.run(1)[0], emu

    def test_stidx_ldidx_roundtrip(self):
        out, _ = self._roundtrip(0.25)
        self.assertEqual(out, raw32(0.5))

    def test_indexing_tracks_h6(self):
        # two values at two indices, read each back -> each its own (true runtime indexing).
        ops = [ScheduledOp('const', 0, (), 0.5), ScheduledOp('const', 1, (), -0.25),
               ScheduledOp('hset', 6, (), 0.25), ScheduledOp('stidx', 0, (0,), None, bank=0, y=0),
               ScheduledOp('hset', 6, (), 0.5), ScheduledOp('stidx', 0, (1,), None, bank=0, y=0),
               ScheduledOp('hset', 6, (), 0.25), ScheduledOp('ldidx', 2, (), None, bank=0, y=0),
               ScheduledOp('store', 0, (2,), None)]
        self.assertEqual(Emulator(Program(ops, {}, 0, 3, {})).run(1)[0], raw32(0.5))
        ops[-2:] = [ScheduledOp('hset', 6, (), 0.5), ScheduledOp('ldidx', 2, (), None, bank=0),
                    ScheduledOp('store', 0, (2,), None)]
        self.assertEqual(Emulator(Program(ops, {}, 0, 3, {})).run(1)[0], raw32(-0.25))

    def test_h6_floor_fractional(self):
        # floor(phase*16384) selects the slot; exact power-of-two fractions are exact in RAW.
        for phase, idx in [(0.0, 0), (0.25, 4096), (0.5, 8192), (0.75, 12288)]:
            _, emu = self._roundtrip(phase)
            self.assertIn(idx, emu.banks[0], f'phase {phase} -> slot {idx}')

    def test_index_clamps_in_range(self):
        # phase*16384 = 20 exceeds a size-16 bank -> clamps to slot 15 (deterministic, no crash).
        _, emu = self._roundtrip(20 / 16384, bank_sizes={0: 16})
        self.assertIn(15, emu.banks[0])
        self.assertNotIn(20, emu.banks[0])

    def test_h6_defaults_zero(self):
        # ldidx with no prior hset reads slot 0 (+ y). Preload bank0[0].
        ops = [ScheduledOp('ldidx', 1, (), None, bank=0, y=0), ScheduledOp('store', 0, (1,), None)]
        prog = Program(ops, {}, 0, 2, {}, {0: {0: raw32(0.125)}})
        self.assertEqual(Emulator(prog).run(1)[0], raw32(0.125))

    def test_emulator_has_hidden_and_banks(self):
        # Runtime-indexed memory state: hidden index registers h4-h7 default 0; banks seed
        # from Program.banks (index -> raw word), copied so a tick cannot mutate the program.
        prog = Program([ScheduledOp('const', 0, (), 0.0), ScheduledOp('store', 0, (0,), None)],
                       {}, 0, 1, {}, {5: {3: raw32(0.5)}})
        emu = Emulator(prog)
        self.assertEqual(emu.hidden, {4: 0, 5: 0, 6: 0, 7: 0})
        self.assertEqual(emu.banks, {5: {3: raw32(0.5)}})
        emu.banks[5][3] = 0
        self.assertEqual(prog.banks[5][3], raw32(0.5))   # program bank unchanged (deep copy)


if __name__ == '__main__':
    unittest.main()
