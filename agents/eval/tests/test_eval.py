import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import run_eval  # noqa: E402

FACTS = run_eval.FACTS


def _facts(db, *args, stdin=None):
    return subprocess.run(FACTS + ["--db", db, *args], input=stdin, text=True, capture_output=True)


class ScoreCase(unittest.TestCase):
    def test_match(self):
        self.assertTrue(run_eval.score_case({"assert_any": ["count"]}, [{"body": "a COUNT field"}]))

    def test_no_match(self):
        self.assertFalse(run_eval.score_case({"assert_any": ["count"]}, [{"body": "a type tag"}]))

    def test_empty_facts(self):
        self.assertFalse(run_eval.score_case({"assert_any": ["count"]}, []))

    def test_no_keywords(self):
        self.assertFalse(run_eval.score_case({"assert_any": []}, [{"body": "count count"}]))

    def test_second_keyword_matches(self):
        self.assertTrue(
            run_eval.score_case({"assert_any": ["crc", "checksum"]}, [{"body": "a checksum over data"}])
        )


class Check(unittest.TestCase):
    def test_committed_cases_valid(self):
        self.assertEqual(run_eval.main(["check"]), 0)


class ScoreDb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "facts.db")
        r = _facts(self.db, "task", "add", "--title", "seed", "--why", "seed",
                   "--kind", "explore", "--role", "explorer")
        self.tid = r.stdout.strip()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ingest(self, subject, body):
        reply = json.dumps({
            "summary": "s",
            "facts": [{"subject": subject, "kind": "finding", "body": body,
                       "evidence": {"command": "xxd", "excerpt": "17"},
                       "confidence": "high", "tags": ["fmt"]}],
            "leads": [], "dead_ends": [], "tools": [],
            "budget": {"turns_used": 1, "status": "ok"},
            "question": None, "handoff": None,
        })
        _facts(self.db, "ingest", "--task", self.tid, "--role", "explorer", "--reply", "-", stdin=reply)

    def test_empty_db_scores_fail(self):
        self.assertEqual(run_eval.facts_in_db(self.db), [])
        self.assertEqual(run_eval.main(["score", "--db", self.db]), 1)  # 0/4, not all pass

    def test_missing_db_scores_fail(self):
        self.assertEqual(run_eval.main(["score", "--db", os.path.join(self.tmp, "nope.db")]), 1)

    def test_one_known_answer_found_others_not(self):
        self._ingest("section-entry.0x10", "the +0x10 field is a per-section item COUNT, not a type tag")
        facts_list = run_eval.facts_in_db(self.db)
        cases = run_eval.load_cases(run_eval.CASES)
        answered = next(c for c in cases if c["id"] == "section-entry-0x10")
        unanswered = next(c for c in cases if c["id"] == "variation-mask-0x30")
        self.assertTrue(run_eval.score_case(answered, facts_list))
        self.assertFalse(run_eval.score_case(unanswered, facts_list))


if __name__ == "__main__":
    unittest.main()
