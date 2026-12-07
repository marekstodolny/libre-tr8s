# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s contributors <https://github.com/marekstodolny/libre-tr8s>
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unittest
from raw import raw32, unraw32


class TestRaw(unittest.TestCase):
    VECTORS = {0.0:0x00000000, 0.5:0x28000000, 1.0:0x30000000,
               2.0:0x42000000, 3.0:0x43000000, 4.0:0x44000000, -1.0:0xb0000000}

    def test_known_vectors(self):
        for v, w in self.VECTORS.items():
            self.assertEqual(raw32(v), w)

    def test_roundtrip(self):
        for w in self.VECTORS.values():
            self.assertEqual(raw32(unraw32(w)), w)


if __name__ == '__main__':
    unittest.main()
