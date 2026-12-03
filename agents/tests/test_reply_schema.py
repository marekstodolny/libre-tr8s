import json
import unittest
from pathlib import Path

SCHEMA = Path(__file__).resolve().parent.parent / "schemas" / "reply.schema.json"


def load():
    with open(SCHEMA) as f:
        return json.load(f)


class ReplySchemaTest(unittest.TestCase):
    def test_schema_is_valid_json_object_schema(self):
        s = load()
        self.assertTrue(s["$schema"].startswith("https://json-schema.org/"))
        self.assertEqual(s["type"], "object")
        self.assertIs(s["additionalProperties"], False)

    def test_required_top_level_keys(self):
        s = load()
        self.assertEqual(
            set(s["properties"]),
            {"summary", "facts", "leads", "dead_ends", "tools", "budget", "question", "handoff"},
        )
        for k in ("summary", "facts", "leads", "dead_ends", "tools", "budget"):
            self.assertIn(k, s["required"])
        for k in ("question", "handoff"):
            self.assertNotIn(k, s["required"])

    def test_fact_and_lead_item_fields(self):
        s = load()
        fact = s["properties"]["facts"]["items"]["properties"]
        for k in ("subject", "kind", "body", "evidence", "confidence",
                  "fw_version", "tags", "relates_to", "local_only"):
            self.assertIn(k, fact)
        ev = fact["evidence"]["properties"]
        for k in ("command", "tool", "input_file", "input_checksum", "output_digest", "excerpt"):
            self.assertIn(k, ev)
        lead = s["properties"]["leads"]["items"]["properties"]
        for k in ("title", "why_interesting", "cheapest_next_test", "priority",
                  "parent_lead", "cost_estimate_usd"):
            self.assertIn(k, lead)
        de = s["properties"]["dead_ends"]["items"]["properties"]
        for k in ("subject", "body", "evidence"):
            self.assertIn(k, de)
        tl = s["properties"]["tools"]["items"]["properties"]
        for k in ("name", "path", "usage", "test_cmd"):
            self.assertIn(k, tl)
        b = s["properties"]["budget"]["properties"]
        self.assertIn("turns_used", b)
        self.assertEqual(b["status"]["enum"], ["complete", "checkpoint", "exhausted"])

    def test_required_set_is_pinned(self):
        s = load()
        self.assertEqual(set(s["required"]),
                         {"summary", "facts", "leads", "dead_ends", "tools", "budget"})

    def test_enums_and_nullables(self):
        s = load()
        fact = s["properties"]["facts"]["items"]["properties"]
        self.assertEqual(fact["kind"]["enum"],
                         ["finding", "symbol", "hypothesis", "refutation", "note", "question", "answer"])
        self.assertEqual(fact["confidence"]["enum"], ["low", "medium", "high"])
        self.assertEqual(s["properties"]["budget"]["properties"]["status"]["enum"],
                         ["complete", "checkpoint", "exhausted"])
        for k in ("question", "handoff"):
            self.assertIn("null", s["properties"][k]["type"])


if __name__ == "__main__":
    unittest.main()
