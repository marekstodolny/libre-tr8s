import importlib.util
import os
import unittest
from importlib.machinery import SourceFileLoader

_HERE = os.path.dirname(__file__)
_SRC = os.path.join(_HERE, "..", "bin", "check-balance")
# check-balance has no .py extension, so give importlib an explicit source loader.
_loader = SourceFileLoader("check_balance", _SRC)
_spec = importlib.util.spec_from_loader("check_balance", _loader)
cb = importlib.util.module_from_spec(_spec)
_loader.exec_module(cb)


class ExtractKeyTest(unittest.TestCase):
    def test_top_level_key_before_first_table(self):
        cfg = 'api_key = "sk-abc123"\n\n[other]\napi_key = "sk-wrong"\n'
        self.assertEqual(cb.extract_api_key(cfg), "sk-abc123")

    def test_single_quotes_and_whitespace(self):
        cfg = "  api_key =  'sk-xyz'   # comment\n[t]\n"
        self.assertEqual(cb.extract_api_key(cfg), "sk-xyz")

    def test_key_only_inside_table_is_ignored(self):
        # A key that appears only after a [table] header is not the top-level key.
        cfg = "[deepseek]\napi_key = \"sk-intable\"\n"
        self.assertEqual(cb.extract_api_key(cfg), "")

    def test_missing_key(self):
        self.assertEqual(cb.extract_api_key("# nothing here\n"), "")


class ParseBalanceTest(unittest.TestCase):
    def test_parses_usd_total(self):
        obj = {"is_available": True, "balance_infos": [
            {"currency": "USD", "total_balance": "8.02",
             "granted_balance": "0.00", "topped_up_balance": "8.02"}]}
        self.assertAlmostEqual(cb.parse_balance_usd(obj), 8.02)

    def test_prefers_usd_when_multiple_currencies(self):
        obj = {"balance_infos": [
            {"currency": "CNY", "total_balance": "50.0"},
            {"currency": "USD", "total_balance": "3.5"}]}
        self.assertAlmostEqual(cb.parse_balance_usd(obj), 3.5)

    def test_not_available_reads_as_zero(self):
        # DeepSeek flags a dry/expired account with is_available False: treat as empty.
        obj = {"is_available": False, "balance_infos": [
            {"currency": "USD", "total_balance": "8.02"}]}
        self.assertEqual(cb.parse_balance_usd(obj), 0.0)

    def test_empty_infos_is_zero(self):
        self.assertEqual(cb.parse_balance_usd({"balance_infos": []}), 0.0)


class DecideTest(unittest.TestCase):
    def test_at_or_above_floor_ok(self):
        self.assertEqual(cb.decide(8.02, 1.0), 0)
        self.assertEqual(cb.decide(1.0, 1.0), 0)

    def test_below_floor_is_low(self):
        self.assertEqual(cb.decide(0.5, 1.0), cb.EXIT_LOW)

    def test_exit_low_is_distinct_from_error(self):
        self.assertNotIn(cb.EXIT_LOW, (0, cb.EXIT_ERROR))


if __name__ == "__main__":
    unittest.main()
