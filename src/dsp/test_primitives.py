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
