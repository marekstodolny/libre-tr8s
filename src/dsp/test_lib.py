# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib  # noqa: E402
from dsl import Builder  # noqa: E402
from compiler import render  # noqa: E402

TOL = 1e-3   # RAW truncation tolerance


class TestLib(unittest.TestCase):
    def test_delay1(self):
        b = Builder()
        out = lib.delay1(b, b.const(0.5))
        b.output(out)
        self.assertEqual(render(b, 4), [0.0, 0.5, 0.5, 0.5])

    def test_delay1_init(self):
        b = Builder()
        b.output(lib.delay1(b, b.const(0.25), init=-0.5))
        self.assertAlmostEqual(render(b, 1)[0], -0.5, places=5)

    def test_one_pole_lp_step_converges(self):
        # Step input 0.5: the LP output rises monotonically toward 0.5.
        b = Builder()
        b.output(lib.one_pole_lp(b, b.const(0.5), 0.2))
        out = render(b, 200)
        self.assertTrue(all(out[i] <= out[i + 1] + TOL for i in range(len(out) - 1)))
        self.assertAlmostEqual(out[-1], 0.5, delta=1e-2)

    def test_ring_delay_constant(self):
        # a 3-sample ring-buffer delay of a constant: 0 while the buffer (init 0) drains, then 0.5.
        b = Builder()
        b.output(lib.delay(b, b.const(0.5), 3))
        self.assertEqual(render(b, 7), [0.0, 0.0, 0.0, 0.5, 0.5, 0.5, 0.5])

    def _ramp_delay_graph(self, D, delayed):
        b = Builder()
        ph = b.state(0.0)
        nxt = b.wrap(ph + b.const(0.1))
        b.assign(ph, nxt)
        b.output(lib.delay(b, nxt, D) if delayed else nxt)
        return b

    def test_ring_delay_matches_shift(self):
        # delay(signal, D)[t] == signal[t-D] (0 before the signal reaches the tap).
        D = 2
        plain = render(self._ramp_delay_graph(D, False), 12)
        delayed = render(self._ramp_delay_graph(D, True), 12)
        for t in range(D):
            self.assertAlmostEqual(delayed[t], 0.0, places=4)
        for t in range(D, 12):
            self.assertAlmostEqual(delayed[t], plain[t - D], places=4)

    def test_ring_delay_seal(self):
        from asm import assemble          # noqa: E402
        from disasm import run_words      # noqa: E402
        from emu import Emulator          # noqa: E402
        from compiler import compile_graph  # noqa: E402
        b = Builder()
        ph = b.state(0.0)
        nxt = b.wrap(ph + b.const(0.03))
        b.assign(ph, nxt)
        b.output(lib.delay(b, nxt, 5, max_delay=9))
        prog = compile_graph(b)
        emu = Emulator(prog).samples(40)
        for words in (assemble(prog), assemble(prog, pack=True)):
            seal = run_words(words, prog.init, prog.out_cell, 40, prog.banks, prog.bank_sizes)
            self.assertEqual(emu, seal)

    def test_ring_delay_coexists_with_wavetable(self):
        # a delay buffer and a wavetable share bank0 at distinct offsets.
        b = Builder()
        wt = b.wavetable([0.0, 0.25, 0.5, 0.75], b.const(0.5))   # -> 0.5
        d = lib.delay(b, wt, 2)
        b.output(d)
        out = render(b, 5)
        self.assertEqual(out[:2], [0.0, 0.0])
        self.assertAlmostEqual(out[2], 0.5, places=4)

    def _ramp_delaymod_graph(self, D, delayed):
        b = Builder()
        ph = b.state(0.0)
        nxt = b.wrap(ph + b.const(0.1))
        b.assign(ph, nxt)
        b.output(lib.delay_mod(b, nxt, b.const(float(D)), max_delay=8) if delayed else nxt)
        return b

    def test_delay_mod_constant_matches_shift(self):
        # a constant delay signal reproduces the fixed delay: out[t] == signal[t-D].
        D = 2
        plain = render(self._ramp_delaymod_graph(D, False), 12)
        delayed = render(self._ramp_delaymod_graph(D, True), 12)
        for t in range(D, 12):
            self.assertAlmostEqual(delayed[t], plain[t - D], places=3)

    def test_delay_mod_tap_moves_with_signal(self):
        # two different constant delay signals read different past samples of the same ramp.
        d2 = render(self._ramp_delaymod_graph(2, True), 12)
        d5 = render(self._ramp_delaymod_graph(5, True), 12)
        self.assertNotAlmostEqual(d2[11], d5[11], places=3)

    def test_delay_mod_seal(self):
        from asm import assemble          # noqa: E402
        from disasm import run_words      # noqa: E402
        from emu import Emulator          # noqa: E402
        from compiler import compile_graph  # noqa: E402
        b = Builder()
        ph = b.state(0.0)
        nxt = b.wrap(ph + b.const(0.03))
        b.assign(ph, nxt)
        dsig = b.const(4.0) + nxt * b.const(2.0)          # runtime-varying delay in ~[2,6]
        b.output(lib.delay_mod(b, nxt, dsig, max_delay=9))
        prog = compile_graph(b)
        emu = Emulator(prog).samples(40)
        for words in (assemble(prog), assemble(prog, pack=True)):
            seal = run_words(words, prog.init, prog.out_cell, 40, prog.banks, prog.bank_sizes)
            self.assertEqual(emu, seal)

    def _ramp_fracdelay_graph(self, d, delayed, max_delay=16):
        b = Builder()
        ph = b.state(0.0)
        nxt = b.wrap(ph + b.const(0.1))
        b.assign(ph, nxt)
        b.output(lib.delay_mod_frac(b, nxt, b.const(float(d)), max_delay) if delayed else nxt)
        return b

    def test_frac_delay_integer_matches_shift(self):
        # an integer delay signal (f=0) reproduces the fixed delay: out[t] == signal[t-D].
        D = 4
        plain = render(self._ramp_fracdelay_graph(D, False), 16)
        delayed = render(self._ramp_fracdelay_graph(D, True), 16)
        for t in range(D + 1, 16):
            self.assertAlmostEqual(delayed[t], plain[t - D], places=3)

    def test_frac_delay_linear_interpolation(self):
        # d=4.5 must read HALFWAY between taps 4 and 5: compare to an explicit numpy linear-interp
        # reference over the same ramp input.
        d = 4.5
        D = int(d)
        f = d - D
        plain = render(self._ramp_fracdelay_graph(d, False), 20)
        delayed = render(self._ramp_fracdelay_graph(d, True), 20)
        for t in range(D + 2, 20):
            ref = plain[t - D] * (1 - f) + plain[t - D - 1] * f
            self.assertAlmostEqual(delayed[t], ref, places=3)

    def test_frac_delay_moves_sub_sample(self):
        # d=4.25 and d=4.75 produce different outputs (the tap resolves sub-sample).
        a = render(self._ramp_fracdelay_graph(4.25, True), 20)
        c = render(self._ramp_fracdelay_graph(4.75, True), 20)
        self.assertNotAlmostEqual(a[19], c[19], places=3)

    def test_frac_delay_seal(self):
        from asm import assemble          # noqa: E402
        from disasm import run_words      # noqa: E402
        from emu import Emulator          # noqa: E402
        from compiler import compile_graph  # noqa: E402
        b = Builder()
        ph = b.state(0.0)
        nxt = b.wrap(ph + b.const(0.03))
        b.assign(ph, nxt)
        dsig = b.const(4.0) + nxt * b.const(2.0)           # runtime-varying fractional delay ~[2,6]
        b.output(lib.delay_mod_frac(b, nxt, dsig, max_delay=9))
        prog = compile_graph(b)
        emu = Emulator(prog).samples(40)
        for words in (assemble(prog), assemble(prog, pack=True)):
            seal = run_words(words, prog.init, prog.out_cell, 40, prog.banks, prog.bank_sizes)
            self.assertEqual(emu, seal)

    def test_comb_impulse_echoes(self):
        # feedback comb of a unit impulse -> echoes at 0, D, 2D scaled by 1, g, g^2.
        b = Builder()
        imp = b.state(1.0)
        b.assign(imp, b.const(0.0))                       # impulse: 1 at t0, then 0
        b.output(lib.comb(b, imp, 3, 0.5, max_delay=8))
        out = render(b, 10)
        self.assertAlmostEqual(out[0], 1.0, places=3)
        self.assertAlmostEqual(out[3], 0.5, places=3)
        self.assertAlmostEqual(out[6], 0.25, places=3)
        for t in (1, 2, 4, 5):
            self.assertAlmostEqual(out[t], 0.0, places=3)

    def test_comb_seal(self):
        from asm import assemble          # noqa: E402
        from disasm import run_words      # noqa: E402
        from emu import Emulator          # noqa: E402
        from compiler import compile_graph  # noqa: E402
        b = Builder()
        ph = b.state(0.0)
        nxt = b.wrap(ph + b.const(0.03))
        b.assign(ph, nxt)
        b.output(lib.comb(b, nxt, 4, 0.6, max_delay=9))
        prog = compile_graph(b)
        emu = Emulator(prog).samples(40)
        for words in (assemble(prog), assemble(prog, pack=True)):
            seal = run_words(words, prog.init, prog.out_cell, 40, prog.banks, prog.bank_sizes)
            self.assertEqual(emu, seal)

    def test_allpass_impulse_response(self):
        # Schroeder allpass of a unit impulse: y0=-g, y_D=1-g^2, then g^k*(1-g^2) at (k+1)D.
        gfb = 0.5
        b = Builder()
        imp = b.state(1.0)
        b.assign(imp, b.const(0.0))
        b.output(lib.allpass(b, imp, 3, gfb, max_delay=12))
        out = render(b, 13)
        self.assertAlmostEqual(out[0], -gfb, places=3)
        self.assertAlmostEqual(out[3], 1 - gfb * gfb, places=3)
        self.assertAlmostEqual(out[6], gfb * (1 - gfb * gfb), places=3)
        self.assertAlmostEqual(out[9], gfb * gfb * (1 - gfb * gfb), places=3)

    def test_allpass_seal(self):
        from asm import assemble          # noqa: E402
        from disasm import run_words      # noqa: E402
        from emu import Emulator          # noqa: E402
        from compiler import compile_graph  # noqa: E402
        b = Builder()
        ph = b.state(0.0)
        nxt = b.wrap(ph + b.const(0.03))
        b.assign(ph, nxt)
        b.output(lib.allpass(b, nxt, 4, 0.5, max_delay=9))
        prog = compile_graph(b)
        emu = Emulator(prog).samples(40)
        for words in (assemble(prog), assemble(prog, pack=True)):
            seal = run_words(words, prog.init, prog.out_cell, 40, prog.banks, prog.bank_sizes)
            self.assertEqual(emu, seal)

    def test_negate(self):
        b = Builder()
        b.output(lib.negate(b, b.const(0.375)))
        self.assertAlmostEqual(render(b, 1)[0], -0.375, places=5)

    def test_negate_of_negative(self):
        b = Builder()
        b.output(lib.negate(b, b.const(-0.5)))
        self.assertAlmostEqual(render(b, 1)[0], 0.5, places=5)

    def test_scale_pow2_attenuate(self):
        b = Builder()
        b.output(lib.scale_pow2(b, b.const(0.5), -2))   # 0.5 * 2**-2 = 0.125
        self.assertAlmostEqual(render(b, 1)[0], 0.125, places=5)

    def test_scale_pow2_amplify(self):
        b = Builder()
        b.output(lib.scale_pow2(b, b.const(0.1), 3))    # 0.1 * 8 = 0.8
        self.assertAlmostEqual(render(b, 1)[0], 0.8, places=4)

    def test_scale_pow2_zero_is_identity(self):
        b = Builder()
        b.output(lib.scale_pow2(b, b.const(0.3), 0))
        self.assertAlmostEqual(render(b, 1)[0], 0.3, places=5)

    def test_scale_pow2_seal(self):
        from asm import assemble          # noqa: E402
        from disasm import run_words      # noqa: E402
        from emu import Emulator          # noqa: E402
        from compiler import compile_graph  # noqa: E402
        b = Builder()
        b.output(lib.scale_pow2(b, lib.negate(b, b.const(0.2)), 2))
        prog = compile_graph(b)
        self.assertEqual(run_words(assemble(prog, pack=True), prog.init, prog.out_cell, 3,
                                   prog.banks, prog.bank_sizes), Emulator(prog).samples(3))

    def test_one_pole_lp_k1_passthrough(self):
        # k=1 passes the input straight through (y = y_prev + 1*(x - y_prev) = x).
        b = Builder()
        b.output(lib.one_pole_lp(b, b.const(0.3), 1.0))
        out = render(b, 5)
        self.assertTrue(all(abs(s - 0.3) < TOL for s in out))

    def test_one_pole_lp_rejects_bad_k(self):
        for bad in (0.0, -0.1, 1.5):
            with self.assertRaises(ValueError):
                lib.one_pole_lp(Builder(), Builder().const(0.0), bad)

    def test_one_pole_hp_blocks_dc(self):
        # High-pass of a constant decays toward 0.
        b = Builder()
        b.output(lib.one_pole_hp(b, b.const(0.5), 0.3))
        out = render(b, 300)
        self.assertLess(abs(out[-1]), 1e-2)

    def test_dc_block_removes_constant(self):
        b = Builder()
        b.output(lib.dc_block(b, b.const(0.4)))
        out = render(b, 1000)
        self.assertLess(abs(out[-1]), 2e-2)      # steady DC is driven out

    def test_dc_block_rejects_bad_r(self):
        for bad in (0.0, 1.0, 1.5):
            with self.assertRaises(ValueError):
                lib.dc_block(Builder(), Builder().const(0.0), bad)

    def test_fir_moving_average(self):
        # A 2-tap [0.5, 0.5] averager on a step 0.0->0.5: first out 0.25, then 0.5.
        b = Builder()
        b.output(lib.fir(b, b.const(0.5), [0.5, 0.5]))
        out = render(b, 3)
        self.assertAlmostEqual(out[0], 0.25, delta=TOL)   # (0.5*0.5 + 0.0*0.5)
        self.assertAlmostEqual(out[1], 0.5, delta=TOL)    # (0.5*0.5 + 0.5*0.5)

    def test_fir_single_tap_is_gain(self):
        b = Builder()
        b.output(lib.fir(b, b.const(0.4), [0.5]))
        self.assertAlmostEqual(render(b, 1)[0], 0.2, delta=TOL)

    def test_fir_empty_rejected(self):
        with self.assertRaises(ValueError):
            lib.fir(Builder(), Builder().const(0.0), [])

    def test_biquad_gain_config(self):
        # b0 only (b1=b2=a1=a2=0) is a plain gain.
        b = Builder()
        b.output(lib.biquad(b, b.const(0.2), 0.5, 0.0, 0.0, 0.0, 0.0))
        self.assertAlmostEqual(render(b, 3)[-1], 0.1, delta=TOL)

    def test_biquad_dc_normalized_lowpass(self):
        # A DC-normalized 2-pole lowpass: steady-state gain 1, stays bounded and in range.
        a1, a2 = -0.3, 0.02
        b0 = 1 + a1 + a2        # (b0+b1+b2)/(1+a1+a2) == 1 with b1=b2=0
        b = Builder()
        b.output(lib.biquad(b, b.const(0.1), b0, 0.0, 0.0, a1, a2))
        out = render(b, 300)
        self.assertAlmostEqual(out[-1], 0.1, delta=1e-3)       # DC gain 1
        self.assertTrue(all(abs(s) < 1.0 for s in out))        # stable, in range

    def test_biquad_matches_float_reference(self):
        # The emulated biquad tracks a float reference within RAW truncation tolerance.
        a1, a2 = -0.3, 0.02
        b0, b1, b2 = 0.36, 0.36, 0.0
        b = Builder()
        b.output(lib.biquad(b, b.const(0.1), b0, b1, b2, a1, a2))
        got = render(b, 60)
        x1 = x2 = y1 = y2 = 0.0
        ref = []
        for _ in range(60):
            y = b0 * 0.1 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            ref.append(y)
            x2, x1 = x1, 0.1
            y2, y1 = y1, y
        self.assertTrue(all(abs(g - r) < 2e-3 for g, r in zip(got, ref)))

    def test_blocks_compose(self):
        # dc_block -> one_pole_lp chains and renders in range.
        b = Builder()
        x = b.const(0.6)
        y = lib.one_pole_lp(b, lib.dc_block(b, x), 0.25)
        b.output(y)
        out = render(b, 100)
        self.assertEqual(len(out), 100)
        self.assertTrue(all(-1.0 <= s < 1.0 for s in out))


if __name__ == '__main__':
    unittest.main()
