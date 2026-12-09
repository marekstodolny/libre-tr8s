# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unittest
from raw import raw32, unraw32
from primitives import PRIMS


class TestPrims(unittest.TestCase):
    def test_add(self):
        self.assertEqual(PRIMS['add'].semantic([raw32(2.0), raw32(3.0)]), raw32(5.0))

    def test_add_truncates_to_silicon(self):
        # HW-confirmed: A.add truncates toward zero like mul/mac. 0.1+0.2 -> 0x24cccccc,
        # one ULP below the round-to-nearest 0x24cccccd.
        x, y = raw32(0.1), raw32(0.2)
        self.assertEqual(PRIMS['add'].semantic([x, y]), 0x24CCCCCC)
        self.assertNotEqual(PRIMS['add'].semantic([x, y]), raw32(unraw32(x) + unraw32(y)))

    def test_wrap_inside(self):
        self.assertEqual(PRIMS['wrap'].semantic([raw32(0.5)]), raw32(0.5))

    def test_wrap_folds(self):
        self.assertEqual(unraw32(PRIMS['wrap'].semantic([raw32(1.5)])), -0.5)  # 1.5 folds into [-1,1)

    def test_wrap_edges(self):
        self.assertEqual(unraw32(PRIMS['wrap'].semantic([raw32(1.0)])), -1.0)  # upper edge wraps in
        self.assertEqual(unraw32(PRIMS['wrap'].semantic([raw32(-1.0)])), -1.0)  # lower edge stays in

    def test_mul_exact(self):
        # Exact products (no low-bit loss) are unchanged.
        self.assertEqual(PRIMS['mul'].semantic([raw32(2.0), raw32(3.0)]), raw32(6.0))
        self.assertEqual(PRIMS['mul'].semantic([raw32(0.5), raw32(-0.25)]), raw32(-0.125))

    def test_mul_truncates_to_silicon(self):
        # Hardware-confirmed (35/35): A.mul = exact product TRUNCATED toward zero, finest exponent.
        cases = [((0.2, 0.2), 0x0a3d70a2),
                 ((0.785398, 0.785398), 0x29de9e1f),
                 ((0.9, 0.95), 0x2dae147a),
                 ((-0.6, 0.6), 0xa5c28f5c)]
        for (x, y), chip in cases:
            self.assertEqual(PRIMS['mul'].semantic([raw32(x), raw32(y)]), chip)
        # and it genuinely differs from the old float-nearest model on an inexact product
        x, y = raw32(0.2), raw32(0.2)
        self.assertNotEqual(PRIMS['mul'].semantic([x, y]), raw32(unraw32(x) * unraw32(y)))

    def test_mul_overflow_raises(self):
        with self.assertRaises(ValueError):
            PRIMS['mul'].semantic([raw32(500.0), raw32(500.0)])  # ~250000 exceeds RAW range (~512)

    def test_mul_underflow_to_zero(self):
        # a product below the finest quantum truncates to +0
        self.assertEqual(PRIMS['mul'].semantic([raw32(2.0 ** -20), raw32(2.0 ** -20)]), 0)

    def test_rsub(self):
        # A.rsub = rY - rX ; semantic([x, y]) = y - x. HW-confirmed (measure_wave1).
        self.assertEqual(PRIMS['rsub'].semantic([raw32(0.25), raw32(0.75)]), raw32(0.5))
        self.assertEqual(PRIMS['rsub'].semantic([raw32(0.5), raw32(-0.5)]), raw32(-1.0))

    def test_min_max(self):
        a, b = raw32(0.25), raw32(0.75)
        self.assertEqual(PRIMS['min'].semantic([a, b]), a)
        self.assertEqual(PRIMS['max'].semantic([a, b]), b)
        n, p = raw32(-0.5), raw32(0.5)
        self.assertEqual(PRIMS['min'].semantic([n, p]), n)
        self.assertEqual(PRIMS['max'].semantic([n, p]), p)

    def test_abs(self):
        # RAW magnitude = sign bit cleared (HW-confirmed sel2 0x0ed0).
        self.assertEqual(PRIMS['abs'].semantic([raw32(-0.75)]), raw32(0.75))
        self.assertEqual(PRIMS['abs'].semantic([raw32(0.5)]), raw32(0.5))
        self.assertEqual(PRIMS['abs'].semantic([raw32(-0.75)]), raw32(-0.75) & 0x7FFFFFFF)

    def test_clamp(self):
        # Hard +-1 saturate; in range returns the input word bit-for-bit (HW-confirmed 0.999).
        self.assertEqual(PRIMS['clamp'].semantic([raw32(1.5)]), raw32(1.0))
        self.assertEqual(PRIMS['clamp'].semantic([raw32(-1.5)]), raw32(-1.0))
        inrange = raw32(0.999)
        self.assertEqual(PRIMS['clamp'].semantic([inrange]), inrange)

    def test_macd_fused(self):
        # A.macD = x*y + d, fused: exact product + d, truncated ONCE. HW-confirmed.
        # mac(-0.6, 0.6, 0.3): chip 0x8f5c28fa (fused) != 0x8f5c28f0 (mul-then-add).
        got = PRIMS['macd'].semantic([raw32(-0.6), raw32(0.6), raw32(0.3)])
        self.assertEqual(got, 0x8F5C28FA)
        separate = PRIMS['add'].semantic([PRIMS['mul'].semantic([raw32(-0.6), raw32(0.6)]), raw32(0.3)])
        self.assertEqual(separate, 0x8F5C28F0)
        self.assertNotEqual(got, separate)
        # exact case
        self.assertEqual(PRIMS['macd'].semantic([raw32(2.0), raw32(3.0), raw32(1.0)]), raw32(7.0))

    def test_fmad_fmsd(self):
        self.assertEqual(PRIMS['fmad'].semantic([raw32(2.0), raw32(3.0), raw32(1.0)]), raw32(7.0))   # 2*3+1
        self.assertEqual(PRIMS['fmsd'].semantic([raw32(2.0), raw32(3.0), raw32(1.0)]), raw32(-5.0))  # -2*3+1

    def test_sum3(self):
        self.assertEqual(PRIMS['sum3'].semantic([raw32(0.25), raw32(0.5), raw32(0.125)]), raw32(0.875))
        # HW-confirmed inexact: 0.2+0.2+0.2 -> 0x29999999
        self.assertEqual(PRIMS['sum3'].semantic([raw32(0.2), raw32(0.2), raw32(0.2)]), 0x29999999)

    def test_cmac_fused(self):
        # M-class coefficient MAC: x*y + c*z, FUSED (one truncation across both products).
        # HW-confirmed on silicon: c=0 -> 6.0, c=2 -> 6.5; the inexact case is fused, one ULP
        # above the product-then-product model.
        self.assertEqual(PRIMS['cmac'].semantic([raw32(2.0), raw32(3.0), raw32(0.0), raw32(0.25)]), 0x46000000)
        self.assertEqual(PRIMS['cmac'].semantic([raw32(2.0), raw32(3.0), raw32(2.0), raw32(0.25)]), 0x46800000)
        got = PRIMS['cmac'].semantic([raw32(0.9), raw32(0.9), raw32(0.1), raw32(0.1)])
        self.assertEqual(got, 0x2D1EB851)  # fused
        separate = PRIMS['add'].semantic([PRIMS['mul'].semantic([raw32(0.9), raw32(0.9)]),
                                          PRIMS['mul'].semantic([raw32(0.1), raw32(0.1)])])
        self.assertEqual(separate, 0x2D1EB850)
        self.assertNotEqual(got, separate)  # fused != product-then-product
        # exact case
        self.assertEqual(PRIMS['cmac'].semantic([raw32(2.0), raw32(3.0), raw32(1.0), raw32(4.0)]), raw32(10.0))

    def test_select(self):
        # C.cond !Z select: (a != b) ? t : f. HW-confirmed (facts 3957/3967).
        t, f = raw32(0.75), raw32(0.25)
        self.assertEqual(PRIMS['select'].semantic([raw32(5.0), raw32(3.0), t, f]), t)   # 5 != 3 -> t
        self.assertEqual(PRIMS['select'].semantic([raw32(3.0), raw32(3.0), t, f]), f)   # 3 == 3 -> f
        self.assertEqual(PRIMS['select'].semantic([raw32(-1.0), raw32(7.0), t, f]), t)  # -1 != 7 -> t

    def test_tri_law(self):
        def tri(u):
            return unraw32(PRIMS['tri'].semantic([raw32(u)]))
        self.assertEqual(tri(0.0), 0.0)
        self.assertEqual(tri(0.25), 0.5)
        self.assertEqual(tri(0.5), 1.0)
        self.assertEqual(tri(-0.25), -0.5)
        self.assertEqual(tri(-0.75), -0.5)
        self.assertEqual(tri(1.25), -0.5)  # folds to -0.75 -> -2*(1-0.75)


if __name__ == '__main__':
    unittest.main()
