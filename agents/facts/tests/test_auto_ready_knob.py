import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402


class AutoReadyKnobTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.conn = facts.connect(self.db)
        facts.init_db(self.conn)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def status(self, lid):
        return self.conn.execute("SELECT status FROM leads WHERE id=?", (lid,)).fetchone()["status"]

    def test_auto_ready_respects_knob(self):
        p = facts.add_lead(self.conn, "root", status="ready")
        c = facts.add_lead(self.conn, "child", parent_lead=p, hops=2, priority=3)
        self.assertEqual(self.status(c), "ready")
        d = facts.add_lead(self.conn, "deep", parent_lead=p, hops=3, priority=3)
        self.assertEqual(self.status(d), "proposed")
        e = facts.add_lead(self.conn, "lowpri", parent_lead=p, hops=1, priority=2)
        self.assertEqual(self.status(e), "proposed")

    def test_stricter_knob_keeps_child_proposed(self):
        p = facts.add_lead(self.conn, "root", status="ready")
        c = facts.add_lead(self.conn, "child", parent_lead=p, hops=2, priority=3, within_hops=1)
        self.assertEqual(self.status(c), "proposed")
        c2 = facts.add_lead(self.conn, "child2", parent_lead=p, hops=1, priority=3, min_priority=4)
        self.assertEqual(self.status(c2), "proposed")

    def test_looser_knob_readies_deeper_child(self):
        p = facts.add_lead(self.conn, "root", status="ready")
        c = facts.add_lead(self.conn, "deep", parent_lead=p, hops=4, priority=2,
                           within_hops=4, min_priority=2)
        self.assertEqual(self.status(c), "ready")

    def test_orphan_lead_never_auto_readies(self):
        c = facts.add_lead(self.conn, "orphan", hops=0, priority=5)
        self.assertEqual(self.status(c), "proposed")

    def _cli(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = facts.main(["--db", self.db] + list(argv))
        self.assertEqual(rc, 0)
        return int(out.getvalue().strip())

    def test_cli_lead_add_knob_flags(self):
        p = facts.add_lead(self.conn, "root", status="ready")
        a = self._cli("lead", "add", "--title", "x", "--parent", str(p), "--priority", "3",
                      "--hops", "2", "--within-hops", "1")
        self.assertEqual(self.status(a), "proposed")
        b = self._cli("lead", "add", "--title", "y", "--parent", str(p), "--priority", "3",
                      "--hops", "2")
        self.assertEqual(self.status(b), "ready")


if __name__ == "__main__":
    unittest.main()
