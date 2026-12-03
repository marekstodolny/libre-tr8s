"""Tests for facts.py core: schema, init, task rows."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class TestInitAndTasks(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "f.db")

    def test_init_creates_tables(self):
        c = facts.connect(self.db)
        facts.init_db(c)
        names = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
        self.assertTrue({"tasks", "facts", "leads", "tools", "reviews"} <= names)

    def test_init_idempotent(self):
        c = facts.connect(self.db)
        facts.init_db(c)
        facts.init_db(c)  # no raise

    def test_task_ids_sequential(self):
        c = facts.connect(self.db)
        facts.init_db(c)
        self.assertEqual(facts.add_task(c, "t1", "why"), "T-0001")
        self.assertEqual(facts.add_task(c, "t2", "why"), "T-0002")

    def test_task_ids_distinct_same_connection(self):
        c = facts.connect(self.db)
        facts.init_db(c)
        ids = [facts.add_task(c, "t", "w") for _ in range(3)]
        self.assertEqual(ids, ["T-0001", "T-0002", "T-0003"])

    def test_db_flag_required(self):
        with self.assertRaises(SystemExit):
            facts.main(["task", "add", "--title", "a", "--why", "b"])

    def test_wal_enabled(self):
        c = facts.connect(self.db)
        self.assertEqual(c.execute("pragma journal_mode").fetchone()[0].lower(), "wal")


if __name__ == "__main__":
    unittest.main()
