import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class FactsAddTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)
        self.tid = facts.add_task(self.conn, "t", "w")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = facts.main(["--db", self.db, *args])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue() + err.getvalue()

    def test_add_and_read_back(self):
        fid = facts.add_fact(self.conn, "s", "b", self.tid, "analyst")
        self.assertIsInstance(fid, int)
        row = self.conn.execute("SELECT * FROM facts WHERE id=?", (fid,)).fetchone()
        self.assertEqual(row["author_role"], "analyst")
        self.assertTrue(row["created_at"])
        self.assertEqual(row["local_only"], 0)

    def test_missing_task(self):
        with self.assertRaises(ValueError):
            facts.add_fact(self.conn, "s", "b", "T-9999", "analyst")
        self.assertEqual(self.count(), 0)

    def test_bad_kind(self):
        with self.assertRaises(ValueError):
            facts.add_fact(self.conn, "s", "b", self.tid, "analyst", kind="bogus")
        self.assertEqual(self.count(), 0)

    def test_local_only(self):
        fid = facts.add_fact(self.conn, "s", "b", self.tid, "a", local_only=True)
        row = self.conn.execute("SELECT local_only FROM facts WHERE id=?", (fid,)).fetchone()
        self.assertEqual(row[0], 1)

    def test_cli_requires_task(self):
        rc, _ = self.cli("fact", "add", "--subject", "s", "--body", "b", "--role", "a")
        self.assertNotEqual(rc, 0)
        self.assertEqual(self.count(), 0)

    def test_cli_local_only_and_evidence(self):
        rc, _ = self.cli("fact", "add", "--task", self.tid, "--subject", "s", "--body", "b",
                         "--role", "a", "--new", "--local-only", "--evidence", '{"x":1}')
        self.assertEqual(rc, 0)
        row = self.conn.execute("SELECT * FROM facts").fetchone()
        self.assertEqual(row["local_only"], 1)
        self.assertEqual(row["evidence"], '{"x":1}')

    def test_dedup(self):
        fid = facts.add_fact(self.conn, "sysex.model-byte", "model byte is 0x41", self.tid, "a")
        a = ["fact", "add", "--task", self.tid, "--subject", "sysex.model-byte",
             "--body", "model byte is 0x41", "--role", "a"]
        rc, out = self.cli(*a)
        self.assertNotEqual(rc, 0)
        self.assertIn(str(fid), out)
        self.assertEqual(self.count(), 1)
        rc, _ = self.cli(*a, "--new")
        self.assertEqual(rc, 0)
        n = self.conn.execute("SELECT COUNT(*) FROM facts WHERE subject='sysex.model-byte'").fetchone()[0]
        self.assertEqual(n, 2)

    def test_relates_to_allows_insert(self):
        fid = facts.add_fact(self.conn, "s1", "b1", self.tid, "a")
        rc, _ = self.cli("fact", "add", "--task", self.tid, "--subject", "s1", "--body", "b1",
                         "--role", "a", "--relates-to", str(fid))
        self.assertEqual(rc, 0)
        self.assertEqual(self.count(), 2)


if __name__ == "__main__":
    unittest.main()
