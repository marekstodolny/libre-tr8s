import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class ReviewsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)
        self.tid = facts.add_task(self.conn, "t", "w")
        self.fid = self.fact("s", "b")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def fact(self, subject, body, **kw):
        return facts.add_fact(self.conn, subject, body, self.tid, "analyst",
                              author_provider="deepseek", author_model="deepseek-v3", **kw)

    def test_default_unreviewed(self):
        self.assertEqual(facts.fact_status(self.conn, self.fid), "unreviewed")

    def test_verifier_confirms(self):
        rid = facts.add_review(self.conn, self.fid, "confirmed", "verifier", reviewer_model="opus")
        self.assertIsInstance(rid, int)
        self.assertEqual(facts.fact_status(self.conn, self.fid), "confirmed")

    def test_non_verifier_cannot_confirm(self):
        with self.assertRaises(PermissionError):
            facts.add_review(self.conn, self.fid, "confirmed", "analyst", reviewer_model="opus")
        self.assertEqual(facts.fact_status(self.conn, self.fid), "unreviewed")

    def test_self_confirm_blocked(self):
        with self.assertRaises(PermissionError):
            facts.add_review(self.conn, self.fid, "confirmed", "verifier",
                             reviewer_model="deepseek-v3", reviewer_provider="deepseek")
        self.assertEqual(facts.fact_status(self.conn, self.fid), "unreviewed")

    def test_modelless_confirm_blocked(self):
        with self.assertRaises(PermissionError):
            facts.add_review(self.conn, self.fid, "confirmed", "verifier")
        self.assertEqual(facts.fact_status(self.conn, self.fid), "unreviewed")

    def test_provider_persisted(self):
        facts.add_review(self.conn, self.fid, "confirmed", "verifier",
                         reviewer_model="opus", reviewer_provider="anthropic")
        row = self.conn.execute("SELECT reviewer_provider FROM reviews").fetchone()
        self.assertEqual(row[0], "anthropic")

    def test_self_refute_blocked_other_allowed(self):
        with self.assertRaises(PermissionError):
            facts.add_review(self.conn, self.fid, "refuted", "analyst",
                             reviewer_model="deepseek-v3")
        facts.add_review(self.conn, self.fid, "refuted", "analyst", reviewer_model="opus")
        self.assertEqual(facts.fact_status(self.conn, self.fid), "refuted")

    def test_invalid_verdict(self):
        with self.assertRaises(ValueError):
            facts.add_review(self.conn, self.fid, "maybe", "verifier", reviewer_model="opus")

    def test_latest_wins(self):
        facts.add_review(self.conn, self.fid, "unclear", "analyst", reviewer_model="opus")
        facts.add_review(self.conn, self.fid, "confirmed", "verifier", reviewer_model="opus")
        self.assertEqual(facts.fact_status(self.conn, self.fid), "confirmed")

    def test_superseded(self):
        self.fact("s2", "b2", supersedes=self.fid)
        self.assertEqual(facts.fact_status(self.conn, self.fid), "superseded")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = facts.main(["--db", self.db] + list(args))
        return rc, out.getvalue(), err.getvalue()

    def test_cli(self):
        rc, out, _ = self.run_cli("review", "--fact", str(self.fid), "--verdict", "confirmed",
                                  "--role", "verifier", "--model", "opus")
        self.assertEqual(rc, 0)
        self.assertEqual(facts.fact_status(self.conn, self.fid), "confirmed")
        rc, _, err = self.run_cli("review", "--fact", str(self.fid), "--verdict", "confirmed",
                                  "--role", "analyst", "--model", "opus")
        self.assertEqual(rc, 1)
        self.assertIn("error", err)


if __name__ == "__main__":
    unittest.main()
