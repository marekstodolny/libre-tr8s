import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class LeadsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def status(self, lid):
        return self.conn.execute("SELECT status FROM leads WHERE id=?", (lid,)).fetchone()[0]

    def ready(self, title, priority=3):
        return facts.add_lead(self.conn, title, priority=priority, status="ready")

    def test_auto_ready_rule(self):
        root = facts.add_lead(self.conn, "root")
        self.assertEqual(self.status(root), "proposed")
        a = facts.add_lead(self.conn, "a", parent_lead=root, hops=1, priority=4)
        self.assertEqual(self.status(a), "ready")
        self.assertEqual(self.status(facts.add_lead(self.conn, "b", parent_lead=root, hops=3,
                                                    priority=4)), "proposed")
        self.assertEqual(self.status(facts.add_lead(self.conn, "c", parent_lead=root, hops=1,
                                                    priority=2)), "proposed")
        self.assertEqual(self.status(facts.add_lead(self.conn, "d", hops=1, priority=4)),
                         "proposed")

    def test_claim_nonpositive_limit_claims_nothing(self):
        ids = [self.ready("l%d" % i) for i in range(3)]
        self.assertEqual(facts.claim_leads(self.conn, -1), [])
        self.assertEqual(facts.claim_leads(self.conn, 0), [])
        for i in ids:
            self.assertEqual(self.status(i), "ready")

    def test_auto_ready_only_promotes_proposed(self):
        root = facts.add_lead(self.conn, "root")
        dead = facts.add_lead(self.conn, "d", parent_lead=root, hops=1, priority=4,
                              status="dead")
        self.assertEqual(self.status(dead), "dead")
        prop = facts.add_lead(self.conn, "p", parent_lead=root, hops=1, priority=4)
        self.assertEqual(self.status(prop), "ready")

    def test_claim_marks_and_no_double_claim(self):
        ids = [self.ready("l%d" % i) for i in range(3)]
        t = facts.add_task(self.conn, "t", "w")
        first = facts.claim_leads(self.conn, 2, task_id=t)
        self.assertEqual(len(first), 2)
        for r in first:
            self.assertEqual(r["status"], "claimed")
            self.assertEqual(r["claimed_by_task"], t)
            self.assertEqual(self.status(r["id"]), "claimed")
        second = facts.claim_leads(self.conn, 2)
        self.assertEqual(len(second), 1)
        self.assertFalse({r["id"] for r in first} & {r["id"] for r in second})
        self.assertEqual({r["id"] for r in first + second}, set(ids))
        self.assertEqual(facts.claim_leads(self.conn, 2), [])

    def test_claim_ordering(self):
        low = self.ready("low", priority=2)
        high = self.ready("high", priority=5)
        mid = self.ready("mid", priority=3)
        got = [r["id"] for r in facts.claim_leads(self.conn, 2)]
        self.assertEqual(sorted(got), sorted([high, mid]))
        self.assertEqual(self.status(low), "ready")
        self.assertEqual(facts.claim_leads(self.conn, 1)[0]["id"], low)

    def test_daily_cap(self):
        lid = self.ready("x")
        self.assertEqual(facts.claim_leads(self.conn, 5, spend_today=12.0, daily_cap=10.0), [])
        self.assertEqual(self.status(lid), "ready")
        self.assertEqual(len(facts.claim_leads(self.conn, 5, spend_today=1.0, daily_cap=10.0)), 1)

    def test_close_and_reopen(self):
        lid = self.ready("x")
        facts.claim_leads(self.conn, 1)
        facts.close_lead(self.conn, lid, "done")
        self.assertEqual(self.status(lid), "done")
        facts.close_lead(self.conn, lid, "ready")
        self.assertEqual(facts.claim_leads(self.conn, 1)[0]["id"], lid)
        with self.assertRaises(ValueError):
            facts.close_lead(self.conn, lid, "bogus")

    def test_spend_today(self):
        t1 = facts.add_task(self.conn, "a", "w")
        t2 = facts.add_task(self.conn, "b", "w")
        facts.add_task(self.conn, "c", "w")  # NULL cost
        old = facts.add_task(self.conn, "old", "w")
        self.conn.execute("UPDATE tasks SET cost=1.5 WHERE id=?", (t1,))
        self.conn.execute("UPDATE tasks SET cost=2.0 WHERE id=?", (t2,))
        self.conn.execute("UPDATE tasks SET cost=99, created_at='2000-01-01T00:00:00Z' "
                          "WHERE id=?", (old,))
        self.conn.commit()
        self.assertAlmostEqual(facts.spend_today(self.conn), 3.5)

    def test_open_leads(self):
        facts.add_lead(self.conn, "p1")
        self.ready("r1")
        self.assertEqual([r["title"] for r in facts.open_leads(self.conn)], ["p1"])
        self.assertEqual([r["title"] for r in facts.open_leads(self.conn, status="ready")], ["r1"])

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = facts.main(["--db", self.db] + list(argv))
        return rc, out.getvalue()

    def test_cli(self):
        rc, out = self.run_cli("lead", "add", "--title", "T", "--priority", "4")
        self.assertEqual((rc, out.strip()), (0, "1"))
        self.run_cli("lead", "close", "1", "--status", "ready")
        rc, out = self.run_cli("lead", "claim", "--limit", "5", "--daily-cap", "10",
                               "--spend-today", "11", "--json")
        self.assertEqual(json.loads(out), [])
        rc, out = self.run_cli("lead", "claim", "--limit", "5", "--json")
        self.assertEqual(json.loads(out)[0]["status"], "claimed")
        rc, out = self.run_cli("lead", "list", "--status", "claimed", "--json")
        self.assertEqual(len(json.loads(out)), 1)


if __name__ == "__main__":
    unittest.main()
