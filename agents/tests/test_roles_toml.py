import tomllib
import unittest
from pathlib import Path

ROLES = Path(__file__).resolve().parent.parent / "roles.toml"


def load():
    with open(ROLES, "rb") as f:
        return tomllib.load(f)


class RolesTomlTest(unittest.TestCase):
    def test_three_worker_roles_with_budgets(self):
        d = load()
        for r in ("explorer", "analyst", "crosscheck"):
            role = d["roles"][r]
            self.assertTrue(isinstance(role["model"], str) and role["model"])
            self.assertIn(role["task_kind"], ("explore", "task", "crosscheck"))
            self.assertGreater(role["max_turns"], 0)
            self.assertGreater(role["max_tokens"], 0)
            self.assertGreater(role["max_minutes"], 0)
        self.assertEqual(d["roles"]["explorer"]["model"], "deepseek/deepseek-flash")
        self.assertEqual(d["roles"]["analyst"]["model"], "deepseek/deepseek-flash")
        self.assertEqual(d["roles"]["crosscheck"]["model"], "deepseek/deepseek-v4-pro")
        self.assertEqual(d["roles"]["explorer"]["follow_lead_hops"], 2)
        self.assertEqual(d["roles"]["explorer"]["checkpoint_at_fraction"], 0.5)

    def test_exact_budgets_and_ordering(self):
        r = load()["roles"]
        got = {k: (v["max_turns"], v["max_minutes"], v["max_tokens"]) for k, v in r.items()}
        self.assertEqual(got["explorer"], (40, 20, 200000))
        self.assertEqual(got["analyst"], (15, 8, 80000))
        self.assertEqual(got["crosscheck"], (12, 8, 80000))
        for axis in ("max_turns", "max_minutes", "max_tokens"):
            self.assertGreater(r["explorer"][axis], r["analyst"][axis])
            self.assertGreaterEqual(r["analyst"][axis], r["crosscheck"][axis])

    def test_spend_cap_and_auto_ready(self):
        d = load()
        self.assertEqual(d["defaults"]["provider"], "opencode")
        self.assertEqual(d["defaults"]["daily_spend_cap_usd"], 10)
        self.assertEqual(d["auto_ready"]["within_hops"], 2)
        self.assertEqual(d["auto_ready"]["min_priority"], 3)


if __name__ == "__main__":
    unittest.main()
