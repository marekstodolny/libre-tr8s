import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


def reply(fact):
    return {"summary": "s", "facts": [fact], "leads": [], "dead_ends": [], "tools": [],
            "budget": {"turns_used": 1, "status": "complete"}}


def a_fact(subject, body, fw="v3.00", **kw):
    f = {"subject": subject, "kind": "finding", "body": body, "evidence": {"command": "x"},
         "confidence": "medium", "fw_version": fw}
    f.update(kw)
    return f


class DedupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        self.addCleanup(self.conn.close)
        facts.init_db(self.conn)
        self.tid = facts.add_task(self.conn, "t", "w")

    def relates_of(self, subject):
        return self.conn.execute("SELECT relates_to FROM facts WHERE subject=? ORDER BY id DESC"
                                 " LIMIT 1", (subject,)).fetchone()[0]

    # ---- similar_facts unit ----
    def test_address_overlap_same_fw(self):
        a = facts.add_fact(self.conn, "reset entry", "runs at 0x60000000 then 0x010047A5",
                           self.tid, "explorer", fw_version="v3.00")
        hits = facts.similar_facts(self.conn, "boot start",
                                   "first code 0x60000000, branch 0x010047a5", fw_version="v3.00")
        self.assertIn(a, [r["id"] for r in hits])

    # These probe the address path alone: wording differs enough that the substring path
    # (which is fw-agnostic) never fires, so only the fw-scoped overlap could match.
    def test_overlap_needs_fw(self):
        facts.add_fact(self.conn, "reset entry", "first 0x60000000 then 0x010047A5", self.tid,
                       "explorer", fw_version="v3.00")
        self.assertEqual(
            facts.similar_facts(self.conn, "boot", "entry 0x60000000, tail 0x010047a5"), [])

    def test_overlap_cross_fw_no_match(self):
        facts.add_fact(self.conn, "reset entry", "first 0x60000000 then 0x010047A5", self.tid,
                       "explorer", fw_version="v3.00")
        self.assertEqual(
            facts.similar_facts(self.conn, "boot", "entry 0x60000000, tail 0x010047a5",
                                fw_version="v2.50"), [])

    def test_one_shared_addr_not_enough(self):
        facts.add_fact(self.conn, "reset entry", "only 0x60000000 here", self.tid, "explorer",
                       fw_version="v3.00")
        self.assertEqual(
            facts.similar_facts(self.conn, "boot", "start 0x60000000 go", fw_version="v3.00"), [])

    def test_substring_still_matches_without_fw(self):
        a = facts.add_fact(self.conn, "sysex.model", "model byte 0x41", self.tid, "explorer")
        hits = facts.similar_facts(self.conn, "sysex.model", "model byte 0x41")
        self.assertEqual([r["id"] for r in hits], [a])

    # ---- ingest auto-relate ----
    def test_ingest_links_address_duplicate(self):
        a = facts.add_fact(self.conn, "reset entry", "runs 0x60000000 then 0x010047A5",
                           self.tid, "explorer", fw_version="v3.00")
        out = facts.ingest_reply(
            self.conn, self.tid,
            reply(a_fact("boot path", "entry 0x60000000, tail 0x010047a5")),
            author_role="explorer")
        self.assertEqual(out["linked"], 1)
        self.assertEqual(self.relates_of("boot path"), a)

    def test_ingest_does_not_link_unrelated(self):
        facts.add_fact(self.conn, "reset entry", "0x60000000 0x010047A5", self.tid, "explorer",
                       fw_version="v3.00")
        out = facts.ingest_reply(
            self.conn, self.tid,
            reply(a_fact("sysex", "model byte 0x41 only")), author_role="explorer")
        self.assertEqual(out["linked"], 0)
        self.assertIsNone(self.relates_of("sysex"))

    def test_ingest_preserves_worker_relates_to(self):
        a = facts.add_fact(self.conn, "anchor", "x", self.tid, "explorer")
        b = facts.add_fact(self.conn, "other", "0x60000000 0x010047A5", self.tid, "explorer",
                           fw_version="v3.00")
        out = facts.ingest_reply(
            self.conn, self.tid,
            reply(a_fact("new", "0x60000000 0x010047a5 region", relates_to=a)),
            author_role="explorer")
        self.assertEqual(out["linked"], 0)              # worker's choice was kept
        self.assertEqual(self.relates_of("new"), a)     # not auto-set to b
        self.assertNotEqual(a, b)

    # ---- fact add CLI refuses on address overlap ----
    def test_cli_fact_add_refuses_address_dup(self):
        facts.add_fact(self.conn, "reset", "0x60000000 0x010047A5", self.tid, "explorer",
                       fw_version="v3.00")
        rc = facts.main(["--db", self.db, "fact", "add", "--task", self.tid,
                         "--subject", "boot", "--body", "0x60000000 0x010047a5", "--role", "a",
                         "--fw", "v3.00"])
        self.assertNotEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
