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
