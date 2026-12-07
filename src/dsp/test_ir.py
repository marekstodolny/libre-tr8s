# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s contributors <https://github.com/marekstodolny/libre-tr8s>
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unittest
from ir import Graph, Value


class TestIR(unittest.TestCase):
    def test_state_add_wrap_assign_output(self):
        g = Graph()
        p = g.state(0.0)
        q = g.wrap(g.add(p, g.const(0.25)))
        g.assign(p, q)
        g.output(q)
        self.assertIs(g.out, q)
        self.assertEqual(len(g.assignments), 1)
        self.assertEqual(g.assignments[0], (p, q))
        self.assertEqual(q.op, 'wrap')
        self.assertEqual(q.args[0].op, 'add')


if __name__ == '__main__':
    unittest.main()
