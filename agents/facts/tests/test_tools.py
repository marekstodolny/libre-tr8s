import contextlib
import hashlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class ToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_add_find_use(self):
        facts.add_tool(self.conn, "hexparse", "/nope/hexparse.py", "Parser for synthetic hex",
                       "python3 hexparse.py --selftest", "T-1")
        self.assertEqual([r["name"] for r in facts.find_tools(self.conn, "parser")], ["hexparse"])
        self.assertEqual(facts.find_tools(self.conn, "zzz"), [])
        self.assertEqual(facts.use_tool(self.conn, "hexparse"), 1)
        self.assertEqual(facts.use_tool(self.conn, "hexparse"), 2)

    def test_sha256_and_upsert(self):
        p = os.path.join(self.tmp.name, "tool.py")
        with open(p, "wb") as f:
            f.write(b"print('x')\n")
        facts.add_tool(self.conn, "t", p, "old usage", "true", "T-1")
        row = self.conn.execute("SELECT * FROM tools WHERE name='t'").fetchone()
        self.assertEqual(row["sha256"], hashlib.sha256(b"print('x')\n").hexdigest())
        self.assertEqual(row["status"], "scratch")
        facts.use_tool(self.conn, "t")
        facts.add_tool(self.conn, "t", p, "new usage", "true", "T-2", status="graduated")
        rows = self.conn.execute("SELECT * FROM tools").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["usage"], "new usage")
        self.assertEqual(rows[0]["status"], "graduated")
        self.assertEqual(rows[0]["uses"], 1)

    def test_use_unknown_raises(self):
        with self.assertRaises(ValueError):
            facts.use_tool(self.conn, "missing")

    def test_graduate_candidates(self):
        for n in ("a", "b", "c"):
            facts.add_tool(self.conn, n, "/nope/" + n, "u", "true", "T-1")
        facts.use_tool(self.conn, "a")
        facts.use_tool(self.conn, "a")
        facts.use_tool(self.conn, "b")
        facts.add_tool(self.conn, "c", "/nope/c", "u", "true", "T-1", status="graduated")
        facts.use_tool(self.conn, "c")
        facts.use_tool(self.conn, "c")
        self.assertEqual([r["name"] for r in facts.graduate_candidates(self.conn)], ["a"])

    def test_cli(self):
        def run(*a):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = facts.main(["--db", self.db] + list(a))
            return rc, out.getvalue()
        self.assertEqual(run("tool", "add", "--name", "x", "--path", "/nope/x",
                             "--usage", "synthetic parser", "--test", "true",
                             "--task", "T-1")[0], 0)
        self.assertIn("x", run("tool", "find", "parser")[1])
        self.assertEqual(run("tool", "use", "x")[1].strip(), "1")
        run("tool", "use", "x")
        self.assertIn("x", run("tool", "candidates")[1])


if __name__ == "__main__":
    unittest.main()
