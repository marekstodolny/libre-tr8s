import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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
        self.assertIn("v4-pro", d["roles"]["crosscheck"]["model"])
        self.assertEqual(d["roles"]["explorer"]["follow_lead_hops"], 2)
        self.assertEqual(d["roles"]["explorer"]["checkpoint_at_fraction"], 0.5)

    def test_spend_cap_and_auto_ready(self):
        d = load()
        self.assertEqual(d["defaults"]["provider"], "opencode")
        self.assertEqual(d["defaults"]["daily_spend_cap_usd"], 10)
        self.assertEqual(d["auto_ready"]["within_hops"], 2)
        self.assertEqual(d["auto_ready"]["min_priority"], 3)


if __name__ == "__main__":
    unittest.main()
