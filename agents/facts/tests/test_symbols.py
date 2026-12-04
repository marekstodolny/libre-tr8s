import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402

FW = "v3.00"
A = 0x60000000


class SymbolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        self.addCleanup(self.conn.close)
        facts.init_db(self.conn)

    def obs(self, name, addr=A, conf="medium", kind="func", at=None):
        if at is None:
            return facts.add_observation(self.conn, FW, addr, name, kind=kind, confidence=conf)
        self.conn.execute(
            "INSERT INTO symbol_observations (fw_version,address,name,kind,confidence,created_at)"
            " VALUES (?,?,?,?,?,?)", (FW, addr, name, kind, conf, at))
        self.conn.commit()

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = facts.main(["--db", self.db, *args])
        return rc, out.getvalue() + err.getvalue()

    # ---- model ----
    def test_observe_returns_id_and_is_append_only(self):
        a = self.obs("reset_entry")
        b = self.obs("boot_start")  # same address, different name -> coexist
        self.assertNotEqual(a, b)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM symbol_observations WHERE address=?", (A,)).fetchone()[0], 2)

    def test_resolve_flags_consensus_with_no_basis(self):
        # a name backed by neither evidence nor a reasoning note is thin
        facts.add_observation(self.conn, FW, A, "thin_guess", kind="func")
        r = facts.resolve_symbol(self.conn, FW, A)
        self.assertFalse(r["evidenced"])
        _, out = self.cli("symbol", "resolve", "--fw", FW, "--addr", hex(A))
        self.assertIn("no-evidence", out)
        # a reasoning note counts as a basis, so resolve no longer flags it
        b = 0x60000100
        facts.add_observation(self.conn, FW, b, "named", kind="func",
                              note="reached only from the reset vector")
        r2 = facts.resolve_symbol(self.conn, FW, b)
        self.assertTrue(r2["evidenced"])
        _, out2 = self.cli("symbol", "resolve", "--fw", FW, "--addr", hex(b))
        self.assertNotIn("no-evidence", out2)

    def test_bad_kind_raises(self):
        with self.assertRaises(ValueError):
            facts.add_observation(self.conn, FW, A, "x", kind="bogus")

    def test_resolve_none_when_unobserved(self):
        self.assertIsNone(facts.resolve_symbol(self.conn, FW, 0xDEAD))

    def test_resolve_majority_and_contested(self):
        for _ in range(3):
            self.obs("reset_entry")
        self.obs("boot_start")
        r = facts.resolve_symbol(self.conn, FW, A)
        self.assertEqual(r["name"], "reset_entry")
        self.assertEqual((r["count"], r["total"]), (3, 4))
        self.assertTrue(r["contested"])
        self.assertEqual(r["candidates"][0], {"name": "reset_entry", "count": 3})

    def test_resolve_single_not_contested(self):
        self.obs("reset_entry")
        r = facts.resolve_symbol(self.conn, FW, A)
        self.assertFalse(r["contested"])
        self.assertEqual(r["count"], 1)

    def test_confidence_breaks_count_tie(self):
        self.obs("low_name", conf="low")
        self.obs("hi_name", conf="high")
        self.assertEqual(facts.resolve_symbol(self.conn, FW, A)["name"], "hi_name")

    def test_recency_breaks_remaining_tie(self):
        # equal count, equal confidence -> the later observation wins
        self.obs("older", conf="medium", at="2026-01-01T00:00:00Z")
        self.obs("newer", conf="medium", at="2026-06-01T00:00:00Z")
        self.assertEqual(facts.resolve_symbol(self.conn, FW, A)["name"], "newer")

    def test_resolve_all_ordered_by_address(self):
        self.obs("b", addr=0x2000)
        self.obs("a", addr=0x1000)
        got = [(r["address"], r["name"]) for r in facts.resolve_all(self.conn, FW)]
        self.assertEqual(got, [(0x1000, "a"), (0x2000, "b")])

    def test_list_observations_filter(self):
        self.obs("a", addr=0x1000)
        self.obs("b", addr=0x2000)
        self.assertEqual(len(facts.list_observations(self.conn, FW)), 2)
        self.assertEqual(len(facts.list_observations(self.conn, FW, 0x1000)), 1)

    # ---- CLI ----
    def test_cli_observe_resolve_list(self):
        rc, out = self.cli("symbol", "observe", "--fw", FW, "--addr", "0x60000000",
                           "--name", "reset_entry", "--kind", "func", "--role", "explorer")
        self.assertEqual(rc, 0)
        rc, out = self.cli("symbol", "resolve", "--fw", FW, "--addr", "0x60000000")
        self.assertEqual(rc, 0)
        self.assertIn("0x60000000", out)
        self.assertIn("reset_entry", out)
        rc, out = self.cli("symbol", "list", "--fw", FW)
        self.assertIn("reset_entry", out)

    def test_cli_resolve_marks_contested(self):
        self.obs("reset_entry")
        self.obs("boot_start")
        _, out = self.cli("symbol", "resolve", "--fw", FW, "--addr", "0x60000000")
        self.assertIn("CONTESTED", out)

    def test_cli_bad_addr_errors(self):
        rc, out = self.cli("symbol", "observe", "--fw", FW, "--addr", "zzz", "--name", "n")
        self.assertEqual(rc, 1)
        self.assertIn("hex", out)

    def test_cli_bad_kind_errors(self):
        rc, _ = self.cli("symbol", "observe", "--fw", FW, "--addr", "0x10", "--name", "n",
                         "--kind", "bogus")
        self.assertEqual(rc, 1)

    def test_cli_resolve_json(self):
        self.obs("reset_entry")
        rc, out = self.cli("symbol", "resolve", "--fw", FW, "--json")
        self.assertEqual(rc, 0)
        import json
        self.assertEqual(json.loads(out)[0]["name"], "reset_entry")


if __name__ == "__main__":
    unittest.main()
