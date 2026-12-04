import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402

GOOD_EV = json.dumps({"command": "x --y", "excerpt": "zzquux"})


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)
        self.t1 = facts.add_task(self.conn, "one", "w")
        self.t2 = facts.add_task(self.conn, "two", "w")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def fact(self, subject, body="b", task=None, **kw):
        kw.setdefault("author_model", "m-author")
        return facts.add_fact(self.conn, subject, body, task or self.t1, "explorer", **kw)

    def confirm(self, fid, note=None):
        facts.add_review(self.conn, fid, "confirmed", "verifier", reviewer_model="m-ver",
                         note=note)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = facts.main(["--db", self.db] + list(argv))
        return rc, out.getvalue()

    # lint
    def test_lint_clean_is_empty(self):
        self.fact("a", evidence=GOOD_EV)
        self.assertEqual(facts.lint_facts(self.conn), [])

    def test_lint_empty_evidence_and_dangling_relates(self):
        f1 = self.fact("noev", kind="finding", evidence="")
        f2 = self.fact("dang", kind="note", relates_to=9999)
        msgs = "\n".join(facts.lint_facts(self.conn))
        self.assertIn("#%d" % f1, msgs)
        self.assertIn("#%d" % f2, msgs)
        self.assertIn("relates_to", msgs)

    def test_lint_bad_evidence_json_and_missing_command(self):
        f1 = self.fact("nj", evidence="not json")
        f2 = self.fact("nc", evidence=json.dumps({"excerpt": "q"}))
        msgs = facts.lint_facts(self.conn)
        self.assertTrue(any("#%d" % f1 in m and "JSON" in m for m in msgs))
        self.assertTrue(any("#%d" % f2 in m and "command" in m for m in msgs))

    def test_lint_symbol_observation_needs_a_basis(self):
        facts.add_observation(self.conn, "v3.00", 0x60000000, "bare")  # no evidence, no note
        facts.add_observation(self.conn, "v3.00", 0x60000004, "sound",
                              note="derived from the reset trace")      # has a basis
        msgs = "\n".join(facts.lint_facts(self.conn))
        self.assertIn("no evidence and no reasoning note", msgs)
        self.assertIn("0x60000000", msgs)
        self.assertNotIn("0x60000004", msgs)

    def test_lint_task_filter(self):
        self.fact("a", task=self.t1, evidence="")
        self.fact("b", task=self.t2, evidence=GOOD_EV)
        self.assertEqual(facts.lint_facts(self.conn, self.t2), [])
        self.assertTrue(facts.lint_facts(self.conn, self.t1))

    # digest
    def test_digest_only_task_subjects(self):
        self.fact("subj-one", task=self.t1, evidence=GOOD_EV)
        self.fact("subj-two", task=self.t2, evidence=GOOD_EV)
        d = facts.digest(self.conn, self.t1)
        self.assertIn("subj-one", d)
        self.assertNotIn("subj-two", d)
        self.assertLessEqual(len(d.splitlines()), 40)

    # triage
    def test_triage_sections_and_spend(self):
        self.conn.execute("UPDATE tasks SET cost=1.5 WHERE id=?", (self.t1,))
        self.conn.commit()
        q = self.fact("qsubj", kind="question")
        q2 = self.fact("qanswered", kind="question")
        self.fact("ans", kind="answer", relates_to=q2)
        f = self.fact("needs", kind="finding", evidence=GOOD_EV)
        self.fact("dep", kind="note", relates_to=f)
        facts.add_lead(self.conn, "leadtitle")
        out = facts.triage(self.conn)
        for h in ("Open questions", "Proposed leads", "Facts needing checks", "Spend today"):
            self.assertIn(h, out)
        self.assertIn("qsubj", out)
        self.assertNotIn("qanswered", out)
        self.assertIn("leadtitle", out)
        self.assertIn("needs", out)
        self.assertIn("1.50", out)
        self.assertIsNotNone(q)

    def test_triage_priority_by_indegree(self):
        a = self.fact("low-prio", kind="finding", evidence=GOOD_EV)
        b = self.fact("high-prio", kind="symbol", evidence=GOOD_EV)
        self.fact("d1", kind="note", relates_to=b)
        self.fact("d2", kind="note", relates_to=b)
        out = facts.triage(self.conn)
        self.assertLess(out.index("high-prio"), out.index("low-prio"))
        self.assertIsNotNone(a)

    # export
    def test_export_clean(self):
        ok = self.fact("ok-subj", "ok-body", evidence=GOOD_EV, fw_version="1.0")
        self.confirm(ok, note="checked")
        nonote = self.fact("nonote", evidence=GOOD_EV)
        self.confirm(nonote)
        loc = self.fact("loc-subj", evidence=GOOD_EV, local_only=True)
        self.confirm(loc)
        self.fact("unrev-subj", evidence=GOOD_EV)
        rows = facts.export_clean(self.conn)
        subjects = {r["subject"] for r in rows}
        self.assertEqual(subjects, {"ok-subj", "nonote"})
        r = [x for x in rows if x["subject"] == "ok-subj"][0]
        self.assertEqual(set(r), {"subject", "body", "fw_version", "review_note"})
        self.assertEqual(r["review_note"], "checked")
        self.assertIsNone([x for x in rows if x["subject"] == "nonote"][0]["review_note"])
        rc, out = self.run_cli("export", "--clean", "--json")
        self.assertEqual(rc, 0)
        self.assertNotIn("zzquux", out)
        self.assertNotIn("evidence", out)
        self.assertEqual(len(json.loads(out)), 2)
        rc, out = self.run_cli("export", "--clean")
        self.assertNotIn("zzquux", out)
        self.assertIn("ok-subj", out)

    def test_export_task_filter_and_requires_clean(self):
        a = self.fact("in-t1", task=self.t1, evidence=GOOD_EV)
        b = self.fact("in-t2", task=self.t2, evidence=GOOD_EV)
        self.confirm(a)
        self.confirm(b)
        self.assertEqual([r["subject"] for r in facts.export_clean(self.conn, self.t2)],
                         ["in-t2"])
        with contextlib.redirect_stderr(io.StringIO()):
            rc, _ = self.run_cli("export")
        self.assertNotEqual(rc, 0)

    # CLI
    def test_cli_lint_digest_triage(self):
        self.fact("a", evidence="")
        rc, out = self.run_cli("lint")
        self.assertNotEqual(rc, 0)
        self.assertIn("evidence", out)
        rc, out = self.run_cli("digest", "--task", self.t1)
        self.assertEqual(rc, 0)
        rc, out = self.run_cli("triage")
        self.assertEqual(rc, 0)
        self.assertIn("Spend today", out)


if __name__ == "__main__":
    unittest.main()
