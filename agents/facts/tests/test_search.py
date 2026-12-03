import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)
        self.t1 = facts.add_task(self.conn, "t1", "w")
        self.t2 = facts.add_task(self.conn, "t2", "w")
        self.ids = []
        for i in range(4):
            self.ids.append(self.fact("model:byte-%d" % i, "the model byte selects voice %d" % i))
        self.ids.append(self.fact("fmt:init-param.id12", "layout of init param", task=self.t2,
                                  kind="symbol", fw="v3.00", evidence='{"addr":"0x0803a1c0"}'))
        self.ids.append(self.fact("other:thing", "unrelated body about a model", task=self.t2))

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def fact(self, subject, body, task=None, author="m1", **kw):
        fw = kw.pop("fw", None)
        return facts.add_fact(self.conn, subject, body, task or self.t1, "analyst",
                              author_provider="p", author_model=author, fw_version=fw, **kw)

    def test_count_first_and_limit(self):
        total, rows = facts.search_facts(self.conn, "model byte")
        self.assertGreaterEqual(total, 4)
        self.assertLessEqual(len(rows), 3)
        total_all, rows_all = facts.search_facts(self.conn, "model byte", limit=100)
        self.assertEqual(total, total_all)
        self.assertGreater(len(rows_all), 3)

    def test_ranked(self):
        _, rows = facts.search_facts(self.conn, "unrelated", limit=10)
        self.assertEqual(rows[0]["subject"], "other:thing")

    def test_fts_injection_safe(self):
        inputs = ["0x0803a1c0", "fmt:init-param.id12", 'a "b', "a-b",
                  "AND", "NOT x", "(", "*", "a*b", "", "  "]
        for q in inputs:
            with self.subTest(q=q):
                total, rows = facts.search_facts(self.conn, q)
                self.assertIsInstance(total, int)
        total, rows = facts.search_facts(self.conn, "0x0803a1c0")
        self.assertEqual(total, 1)
        total, rows = facts.search_facts(self.conn, "fmt:init-param.id12")
        self.assertEqual([r["subject"] for r in rows], ["fmt:init-param.id12"])

    def test_fts_query_quoting(self):
        self.assertEqual(facts.fts_query('a "b'), '"a" """b"')
        self.assertEqual(facts.fts_query("a-b"), '"a-b"')

    def test_subject_findable(self):
        total, rows = facts.search_facts(self.conn, "init-param")
        self.assertEqual(total, 1)

    def test_hidden_excluded_by_default(self):
        refuted, sup = self.ids[0], self.ids[1]
        facts.add_review(self.conn, refuted, "refuted", "verifier", reviewer_model="other")
        self.fact("model:byte-1", "newer version of the model byte", supersedes=sup)
        total, rows = facts.search_facts(self.conn, "model byte", limit=100)
        got = {r["id"] for r in rows}
        self.assertNotIn(refuted, got)
        self.assertNotIn(sup, got)
        total2, rows2 = facts.search_facts(self.conn, "model byte", limit=100, include_hidden=True)
        got2 = {r["id"] for r in rows2}
        self.assertIn(refuted, got2)
        self.assertIn(sup, got2)
        self.assertEqual(total2, total + 2)
        _, r3 = facts.search_facts(self.conn, "model byte", status="refuted", limit=100)
        self.assertEqual([r["id"] for r in r3], [refuted])

    def test_filters(self):
        _, r = facts.search_facts(self.conn, kind="symbol", limit=100)
        self.assertEqual(len(r), 1)
        _, r = facts.search_facts(self.conn, subject="other:thing", limit=100)
        self.assertEqual(len(r), 1)
        total, _ = facts.search_facts(self.conn, task=self.t2, limit=100)
        self.assertEqual(total, 2)
        _, r = facts.search_facts(self.conn, fw="v3.00", limit=100)
        self.assertEqual(len(r), 1)
        total, _ = facts.search_facts(self.conn, author="m1", limit=100)
        self.assertEqual(total, 6)
        self.conn.execute("UPDATE facts SET created_at='2020-01-01T00:00:00Z' WHERE id=?",
                          (self.ids[0],))
        self.conn.commit()
        total, _ = facts.search_facts(self.conn, since="2021-01-01", limit=100)
        self.assertEqual(total, 5)

    def test_no_query_newest_first(self):
        _, rows = facts.search_facts(self.conn, limit=2)
        self.assertEqual(rows[0]["id"], self.ids[-1])

    def test_fts_synced_on_update_delete(self):
        self.conn.execute("UPDATE facts SET body='zebra stripes' WHERE id=?", (self.ids[0],))
        self.conn.commit()
        self.assertEqual(facts.search_facts(self.conn, "zebra")[0], 1)
        self.conn.execute("DELETE FROM facts WHERE id=?", (self.ids[0],))
        self.conn.commit()
        self.assertEqual(facts.search_facts(self.conn, "zebra")[0], 0)

    def test_show_and_subject(self):
        r = facts.show_fact(self.conn, self.ids[4])
        self.assertEqual(r["subject"], "fmt:init-param.id12")
        self.assertEqual(r["status"], "unreviewed")
        self.fact("fmt:init-param.id12", "second", task=self.t2)
        rows = facts.facts_for_subject(self.conn, "fmt:init-param.id12")
        self.assertEqual(len(rows), 2)
        self.assertLess(rows[0]["id"], rows[1]["id"])
        self.assertEqual(rows[0]["status"], "unreviewed")

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = facts.main(["--db", self.db] + list(argv))
        return rc, out.getvalue()

    def test_cli_human(self):
        rc, out = self.run_cli("search", "model byte")
        self.assertEqual(rc, 0)
        lines = out.splitlines()
        self.assertIn("matches", lines[0])
        self.assertIn("showing 3 best", lines[0])
        self.assertIn("--all", lines[0])
        self.assertEqual(len(lines), 4)

    def test_cli_json(self):
        rc, out = self.run_cli("search", "model byte", "--json")
        data = json.loads(out)
        self.assertIn("count", data)
        self.assertIsInstance(data["results"], list)
        self.assertIsInstance(data["results"][0], dict)
        rc, out = self.run_cli("show", str(self.ids[4]), "--json")
        self.assertEqual(json.loads(out)["subject"], "fmt:init-param.id12")
        rc, out = self.run_cli("subject", "fmt:init-param.id12", "--json")
        self.assertEqual(json.loads(out)["count"], 1)
        rc, out = self.run_cli("search", "--all", "--json")
        self.assertEqual(len(json.loads(out)["results"]), 6)


if __name__ == "__main__":
    unittest.main()
