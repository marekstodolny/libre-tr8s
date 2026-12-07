# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s contributors <https://github.com/marekstodolny/libre-tr8s>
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


if __name__ == '__main__':
    unittest.main()
