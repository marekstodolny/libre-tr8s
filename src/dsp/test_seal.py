# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Whole-encoder fuzz: random programs through both slot-array packing paths
(reference-slot transfers and immediate-overlay const co-packing), sealed against the
independent decoder+emulator and the naive emulation. Seeded, so fully deterministic.

Generator constraints (so the assembler never rejects by design): <= 6 registers, no
`select` (r7 reservation), a single indexed bank (bank0) always preceded by `hset`.
"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm import assemble  # noqa: E402
from disasm import run_words  # noqa: E402
from emu import Emulator  # noqa: E402
from schedule import Program, ScheduledOp  # noqa: E402

N_PROGRAMS = 600
TICKS = 4
N_REGS = 6
STATE_CELLS = (8, 9, 10)
OUT_CELLS = (0, 1)
NOP = 0x0001


def _nn(words):
    return len([w for w in words if w != NOP])


def gen_program(rng):
    ops = [ScheduledOp('const', r, (), rng.choice((0.1, 0.25, -0.3, 0.5, 0.0625)))
           for r in range(N_REGS)]
    for _ in range(rng.randint(4, 14)):
        k = rng.random()
        reg = lambda: rng.randrange(N_REGS)  # noqa: E731
        if k < 0.25:
            ops.append(ScheduledOp(rng.choice(('add', 'mul', 'rsub')), reg(), (reg(), reg()), None))
        elif k < 0.30:
            ops.append(ScheduledOp('sum3', reg(), (reg(), reg(), reg()), None))
        elif k < 0.40:
            ops.append(ScheduledOp(rng.choice(('min', 'max')), reg(), (reg(), reg()), None))
        elif k < 0.55:
            ops.append(ScheduledOp('const', reg(), (), rng.choice((0.125, -0.2, 0.4, 0.75))))
        elif k < 0.68:
            ops.append(ScheduledOp('store', rng.choice(OUT_CELLS), (reg(),), None))
        elif k < 0.78:
            ops.append(ScheduledOp('store_state', rng.choice(STATE_CELLS), (reg(),), None))
        elif k < 0.88:
            ops.append(ScheduledOp('load_state', reg(), (), None, cell=rng.choice(STATE_CELLS)))
        elif k < 0.94:
            ops.append(ScheduledOp('hset', 6, (reg(),), None))
            ops.append(ScheduledOp('stidx', 0, (reg(),), None, bank=0, y=rng.randrange(4)))
        else:
            ops.append(ScheduledOp('hset', 6, (reg(),), None))
            ops.append(ScheduledOp('ldidx', reg(), (), None, bank=0, y=rng.randrange(4)))
    ops.append(ScheduledOp('store', 0, (rng.randrange(N_REGS),), None))
    return Program(ops, {}, 0, N_REGS, {})


class TestSealFuzz(unittest.TestCase):
    def test_fuzz_packing_seal(self):
        rng = random.Random(0x7A58)
        n_packed = n_ref = n_imm = 0
        for n in range(N_PROGRAMS):
            prog = gen_program(rng)
            packed = assemble(prog, pack=True)
            plain = assemble(prog, pack=False)
            want = Emulator(prog).samples(TICKS)
            self.assertEqual(run_words(plain, {}, 0, TICKS), want, f'unpacked, program {n}')
            self.assertEqual(run_words(packed, {}, 0, TICKS), want, f'packed, program {n}')
            self.assertLessEqual(_nn(packed), _nn(plain), f'program {n}')
            if _nn(packed) < _nn(plain):
                n_packed += 1
            if 0x1e05 in packed or 0x1804 in packed:
                n_ref += 1
            if 0x1505 in packed:
                n_imm += 1
        self.assertGreater(n_packed, N_PROGRAMS // 4, 'fuzz stopped exercising packing')
        self.assertGreater(n_ref, 0, 'no reference-slot packet generated')
        self.assertGreater(n_imm, 0, 'no immediate-overlay packet generated')


if __name__ == '__main__':
    unittest.main()
