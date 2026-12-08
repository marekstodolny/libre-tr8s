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

    def test_mul(self):
        x, y = raw32(0.5), raw32(-0.25)
        self.assertEqual(PRIMS['mul'].semantic([x, y]), raw32(unraw32(x) * unraw32(y)))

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
