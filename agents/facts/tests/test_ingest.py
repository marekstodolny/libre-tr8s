import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402

SCHEMA = os.path.join(os.path.dirname(__file__), "..", "..", "schemas", "reply.schema.json")


def full_reply():
    return {
        "summary": "s",
        "facts": [{"subject": "fmt:x", "kind": "finding", "body": "b",
                   "evidence": {"command": "c", "tool": "t", "input_file": "f",
                                "input_checksum": "k", "output_digest": "d", "excerpt": "e"},
                   "confidence": "high", "tags": ["a", "b"]}],
        "leads": [{"title": "L", "why_interesting": "w", "cheapest_next_test": "n",
                   "priority": 4}],
        "tools": [{"name": "p", "path": "x", "usage": "u", "test_cmd": "tc"}],
        "dead_ends": [{"subject": "fmt:y", "body": "nope"}],
        "budget": {"turns_used": 3, "status": "complete"},
        "question": None, "handoff": None,
    }


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)
        self.tid = facts.add_task(self.conn, "t", "why")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def count(self, table):
        return self.conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]

    def test_fixture_matches_schema_required_keys(self):
        with open(SCHEMA) as f:
            req = json.load(f)["required"]
        self.assertTrue(set(req) <= set(full_reply()))

    def test_ingest_maps_all_sections(self):
        out = facts.ingest_reply(self.conn, self.tid, full_reply(), author_role="explorer",
                                 cost=2.0, tokens_in=7, tokens_out=9)
        row = self.conn.execute("SELECT tokens_in, tokens_out FROM tasks WHERE id=?",
                                (self.tid,)).fetchone()
        self.assertEqual((row[0], row[1]), (7, 9))
        self.assertEqual(out, {"facts": 1, "leads": 1, "tools": 1, "dead_ends": 1,
                               "handoff": 0, "question": 0, "linked": 0})
        self.assertEqual(self.conn.execute(
            "SELECT kind FROM facts WHERE subject='fmt:y'").fetchone()["kind"], "dead-end")
        self.assertEqual(self.conn.execute(
            "SELECT tags FROM facts WHERE subject='fmt:x'").fetchone()["tags"], "a,b")
        self.assertEqual(facts.spend_today(self.conn), 2.0)
        self.assertEqual(self.conn.execute("SELECT hops FROM leads").fetchone()["hops"], 1)
        self.assertEqual(self.conn.execute("SELECT author_task FROM tools").fetchone()[0],
                         self.tid)

    def test_ingest_evidence_roundtrips(self):
        r = full_reply()
        facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
        ev = self.conn.execute("SELECT evidence FROM facts WHERE subject='fmt:x'").fetchone()[0]
        self.assertEqual(json.loads(ev), r["facts"][0]["evidence"])

    def test_ingest_question_and_handoff_become_facts(self):
        r = full_reply()
        r["facts"], r["leads"], r["tools"], r["dead_ends"] = [], [], [], []
        r["question"], r["handoff"] = "q?", "resume here"
        out = facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
        self.assertEqual((out["question"], out["handoff"]), (1, 1))
        kinds = {x["kind"]: x["body"] for x in self.conn.execute("SELECT kind, body FROM facts")}
        self.assertEqual(kinds, {"question": "q?", "handoff": "resume here"})

    def lead_status(self):
        return self.conn.execute("SELECT status FROM leads").fetchone()["status"]

    def test_ingest_applies_auto_ready_knob(self):
        p = facts.add_lead(self.conn, "root", status="ready")
        r = full_reply()
        r["leads"][0]["parent_lead"] = p
        facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
        st = self.conn.execute("SELECT status FROM leads WHERE title='L'").fetchone()[0]
        self.assertEqual(st, "ready")
        facts.ingest_reply(self.conn, self.tid, r, author_role="explorer", min_priority=5)
        sts = [x[0] for x in self.conn.execute(
            "SELECT status FROM leads WHERE title='L' ORDER BY id")]
        self.assertEqual(sts, ["ready", "proposed"])
        facts.ingest_reply(self.conn, self.tid, r, author_role="explorer", within_hops=0)
        self.assertEqual(self.conn.execute(
            "SELECT status FROM leads WHERE title='L' ORDER BY id DESC").fetchone()[0],
            "proposed")

    def test_orphan_lead_stays_proposed(self):
        facts.ingest_reply(self.conn, self.tid, full_reply(), author_role="explorer")
        self.assertEqual(self.lead_status(), "proposed")

    def test_ingest_rejects_malformed_reply_atomically(self):
        with self.assertRaises(ValueError):
            facts.ingest_reply(self.conn, self.tid, {"summary": "s"}, author_role="explorer")
        self.assertEqual(self.count("facts"), 0)

    def test_string_dead_ends_are_coerced_not_rejected(self):
        # Flaky workers emit dead_ends as bare strings. The reply must still ingest
        # (facts included), with each string becoming its {subject, body} object.
        r = full_reply()
        r["dead_ends"] = ["the bank-5 view is not the operand memory", "x"]
        out = facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
        self.assertEqual(out["dead_ends"], 2)
        self.assertEqual(out["facts"], 1)  # the finding survived alongside the coerced dead-ends
        bodies = [row[0] for row in self.conn.execute(
            "SELECT body FROM facts WHERE kind='dead-end'").fetchall()]
        self.assertIn("the bank-5 view is not the operand memory", bodies)

    def test_string_leads_are_coerced(self):
        r = full_reply()
        r["leads"] = ["decode the conditional packet"]
        out = facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
        self.assertEqual(out["leads"], 1)

    def test_missing_list_section_defaults_to_empty(self):
        # A reply that omits dead_ends entirely still ingests its facts/leads,
        # rather than being rejected for the missing key.
        r = full_reply()
        del r["dead_ends"]
        out = facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
        self.assertEqual(out["dead_ends"], 0)
        self.assertEqual(out["facts"], 1)

    def test_tool_without_usage_or_test_cmd_ingests(self):
        # reply.schema.json requires only name+path on a tool; usage/test_cmd are optional
        # (an incidental tool like rizin/objdump has no registered test). A tool that omits
        # them must ingest, landing null columns -- not reject the whole reply and lose every
        # fact and lead with it.
        r = full_reply()
        r["tools"] = [{"name": "rizin", "path": "/usr/bin/rizin"}]
        out = facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
        self.assertEqual(out["tools"], 1)
        self.assertEqual(out["facts"], 1)  # the finding survived; not dropped with the reply
        self.assertEqual(self.count("facts"), 2)  # 1 finding + 1 dead-end share the facts table
        row = self.conn.execute(
            "SELECT usage, test_cmd FROM tools WHERE name='rizin'").fetchone()
        self.assertEqual((row[0], row[1]), (None, None))

    def test_tool_fixture_matches_schema_required_keys(self):
        with open(SCHEMA) as f:
            treq = json.load(f)["properties"]["tools"]["items"]["required"]
        self.assertEqual(set(treq), {"name", "path"})

    def test_late_bad_item_writes_nothing(self):
        for mutate in (lambda r: r["tools"][0].pop("name"),
                       lambda r: r["leads"][0].pop("title"),
                       lambda r: r["facts"].append({"subject": "s", "kind": "bogus",
                                                    "body": "b"}),
                       lambda r: r["facts"].append({"subject": "s", "kind": "note"})):
            r = full_reply()
            mutate(r)
            with self.assertRaises(ValueError):
                facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
            for t in ("facts", "leads", "tools"):
                self.assertEqual(self.count(t), 0)

    def test_mid_insert_failure_rolls_back_everything(self):
        r = full_reply()
        r["leads"].append({"title": {"not": "bindable"}})   # passes validation, fails at insert
        with self.assertRaises(Exception):
            facts.ingest_reply(self.conn, self.tid, r, author_role="explorer", cost=1.0)
        for t in ("facts", "leads", "tools"):
            self.assertEqual(self.count(t), 0)
        self.assertIsNone(self.conn.execute("SELECT cost FROM tasks").fetchone()[0])

    def test_tags_must_be_list(self):
        r = full_reply()
        r["facts"][0]["tags"] = "abc"
        with self.assertRaises(ValueError):
            facts.ingest_reply(self.conn, self.tid, r, author_role="explorer")
        self.assertEqual(self.count("facts"), 0)

    def test_cli_unbindable_value_exit_1(self):
        r = full_reply()
        r["leads"].append({"title": {"x": 1}})
        rc, _ = self.run_cli(["ingest", "--task", self.tid, "--reply", "-", "--role", "x"],
                             stdin=json.dumps(r))
        self.assertEqual(rc, 1)
        self.assertEqual(self.count("facts"), 0)

    def test_unknown_task_raises(self):
        with self.assertRaises(ValueError):
            facts.ingest_reply(self.conn, "T-9999", full_reply(), author_role="explorer")
        self.assertEqual(self.count("facts"), 0)

    def run_cli(self, argv, stdin=None):
        out = io.StringIO()
        old = sys.stdin
        if stdin is not None:
            sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out):
                rc = facts.main(["--db", self.db] + argv)
        finally:
            sys.stdin = old
        return rc, out.getvalue()

    def test_cli_ingest_reads_file_and_stdin(self):
        path = os.path.join(self.tmp.name, "r.json")
        with open(path, "w") as f:
            json.dump(full_reply(), f)
        rc, out = self.run_cli(["ingest", "--task", self.tid, "--reply", path, "--role",
                                "explorer", "--cost", "1.0", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["facts"], 1)
        rc, out = self.run_cli(["ingest", "--task", self.tid, "--reply", "-", "--role",
                                "explorer", "--tokens-in", "5"], stdin=json.dumps(full_reply()))
        self.assertEqual(rc, 0)
        self.assertIn("facts", out)
        self.assertEqual(self.conn.execute("SELECT tokens_in FROM tasks WHERE id=?",
                                           (self.tid,)).fetchone()[0], 5)
        self.assertEqual(self.count("facts"), 4)

    def test_cli_ingest_bad_reply_exit_1(self):
        rc, _ = self.run_cli(["ingest", "--task", self.tid, "--reply", "-", "--role", "x"],
                             stdin='{"summary": "s"}')
        self.assertEqual(rc, 1)
        rc, _ = self.run_cli(["ingest", "--task", self.tid, "--reply", "-", "--role", "x"],
                             stdin="not json")
        self.assertEqual(rc, 1)

    def test_cli_ingest_tolerates_markdown_fence_and_prose(self):
        # Models routinely wrap the reply in a ```json fence or add prose around it;
        # ingest must recover the object (the schema check still guards correctness).
        body = json.dumps(full_reply())
        for stdin in ("```json\n%s\n```" % body,
                      "Here is my reply:\n```\n%s\n```\nDone." % body,
                      "Final answer: %s" % body):
            with self.subTest(stdin=stdin[:20]):
                rc, out = self.run_cli(
                    ["ingest", "--task", self.tid, "--reply", "-", "--role",
                     "explorer", "--json"], stdin=stdin)
                self.assertEqual(rc, 0, out)
                self.assertEqual(json.loads(out)["facts"], 1)

    def test_parse_reply_text_rejects_non_object(self):
        for bad in ("not json", "", "```json\nnot json\n```", "[1,2,3]"):
            with self.assertRaises(ValueError):
                facts.parse_reply_text(bad)


if __name__ == "__main__":
    unittest.main()
