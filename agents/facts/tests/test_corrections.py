import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class CorrectionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        self.addCleanup(self.conn.close)
        facts.init_db(self.conn)
        self.tid = facts.add_task(self.conn, "t", "w")

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = facts.main(["--db", self.db, *args])
        return rc, out.getvalue() + err.getvalue()

    def test_clean_fact_has_no_correction(self):
        fid = facts.add_fact(self.conn, "s", "b", self.tid, "explorer")
        self.assertIsNone(facts.correction_for(self.conn, fid))

    def test_superseded_names_superseder(self):
        a = facts.add_fact(self.conn, "s", "old body", self.tid, "explorer")
        b = facts.add_fact(self.conn, "s", "new body", self.tid, "explorer", supersedes=a)
        self.assertEqual(facts.correction_for(self.conn, a), "superseded by #%d" % b)
        self.assertIsNone(facts.correction_for(self.conn, b))

    def test_reviewed_shows_verdict_and_note(self):
        fid = facts.add_fact(self.conn, "s", "b", self.tid, "explorer")
        facts.add_review(self.conn, fid, "confirmed", "verifier", reviewer_model="opus",
                         note="label was AIRCR not CCR")
        c = facts.correction_for(self.conn, fid)
        self.assertIn("review confirmed", c)
        self.assertIn("AIRCR", c)

    def test_latest_review_wins(self):
        fid = facts.add_fact(self.conn, "s", "b", self.tid, "explorer")
        facts.add_review(self.conn, fid, "unclear", "verifier", reviewer_model="m", note="first")
        facts.add_review(self.conn, fid, "refuted", "verifier", reviewer_model="m", note="second")
        self.assertIn("refuted", facts.correction_for(self.conn, fid))
        self.assertIn("second", facts.correction_for(self.conn, fid))

    def test_show_cli_prints_correction_line(self):
        a = facts.add_fact(self.conn, "s", "old", self.tid, "explorer")
        facts.add_fact(self.conn, "s", "new", self.tid, "explorer", supersedes=a)
        rc, out = self.cli("show", str(a))
        self.assertEqual(rc, 0)
        self.assertIn("correction: superseded by #", out)

    def test_show_cli_no_line_when_clean(self):
        fid = facts.add_fact(self.conn, "s", "b", self.tid, "explorer")
        _, out = self.cli("show", str(fid))
        self.assertNotIn("correction:", out)

    def test_subject_cli_marks_correction(self):
        a = facts.add_fact(self.conn, "same", "old", self.tid, "explorer")
        facts.add_fact(self.conn, "same", "new", self.tid, "explorer", supersedes=a)
        _, out = self.cli("subject", "same")
        self.assertIn("superseded by #", out)

    def test_digest_cli_marks_correction(self):
        fid = facts.add_fact(self.conn, "s", "b", self.tid, "explorer")
        facts.add_review(self.conn, fid, "refuted", "verifier", reviewer_model="m", note="wrong")
        _, out = self.cli("digest", "--task", self.tid)
        self.assertIn("review refuted", out)


if __name__ == "__main__":
    unittest.main()
