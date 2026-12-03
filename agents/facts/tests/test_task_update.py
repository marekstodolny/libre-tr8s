import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class TaskUpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def row(self, tid):
        return self.conn.execute(
            "SELECT cost, tokens_in, tokens_out, status, t3_thread_id FROM tasks WHERE id=?",
            (tid,)).fetchone()

    def test_update_sets_only_passed_fields(self):
        tid = facts.add_task(self.conn, "t", "why")
        facts.update_task(self.conn, tid, cost=1.5, tokens_in=100)
        row = self.row(tid)
        self.assertEqual(row["cost"], 1.5)
        self.assertEqual(row["tokens_in"], 100)
        self.assertIsNone(row["tokens_out"])
        self.assertEqual(row["status"], "open")
        facts.update_task(self.conn, tid, status="done")
        row = self.row(tid)
        self.assertEqual(row["cost"], 1.5)
        self.assertEqual(row["status"], "done")

    def test_update_unknown_task_raises(self):
        with self.assertRaises(ValueError):
            facts.update_task(self.conn, "T-9999", cost=1.0)

    def test_updated_cost_counts_toward_spend_today(self):
        tid = facts.add_task(self.conn, "t", "why")
        facts.update_task(self.conn, tid, cost=4.0)
        self.assertEqual(facts.spend_today(self.conn), 4.0)
        self.assertEqual(
            facts.claim_leads(self.conn, 5, spend_today=facts.spend_today(self.conn),
                              daily_cap=4.0), [])

    def test_cli_task_update(self):
        tid = facts.add_task(self.conn, "t", "why")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = facts.main(["--db", self.db, "task", "update", tid, "--cost", "2.5",
                             "--thread", "t3-abc", "--status", "running",
                             "--tokens-in", "7", "--tokens-out", "9"])
        self.assertEqual(rc, 0)
        row = self.row(tid)
        self.assertEqual(row["cost"], 2.5)
        self.assertEqual(row["t3_thread_id"], "t3-abc")
        self.assertEqual(row["status"], "running")
        self.assertEqual((row["tokens_in"], row["tokens_out"]), (7, 9))


if __name__ == "__main__":
    unittest.main()
