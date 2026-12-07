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

    def test_zero_ticks(self):
        self.assertEqual(Emulator(schedule(build_test_phasor_graph())).samples(0), [])


if __name__ == '__main__':
    unittest.main()
