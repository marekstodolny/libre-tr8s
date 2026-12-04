import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import facts  # noqa: E402

FIXED = b"HELLO-FIXED-OUTPUT\n"
FIXED_SHA = hashlib.sha256(FIXED).hexdigest()


class VerifyEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.db = os.path.join(self.root, "t.db")
        self.conn = facts.connect(self.db)
        self.addCleanup(self.conn.close)
        facts.init_db(self.conn)
        self.tid = facts.add_task(self.conn, "t", "w")
        # a repo tool that prints fixed, deterministic bytes
        os.makedirs(os.path.join(self.root, "src"))
        with open(os.path.join(self.root, "src", "echo_fixed.py"), "w") as f:
            f.write("import sys\nsys.stdout.buffer.write(%r)\n" % FIXED)

    def fact(self, evidence):
        return facts.add_fact(self.conn, "subj", "body", self.tid, "explorer",
                              evidence=json.dumps(evidence))

    def verify(self, evidence, **kw):
        return facts.verify_evidence(self.conn, self.fact(evidence), self.root, **kw)

    def write_input(self, name, data):
        p = os.path.join(self.root, name)
        with open(p, "wb") as f:
            f.write(data)
        return name

    # ---- input checksum ----
    def test_input_ok(self):
        self.write_input("in.bin", b"abc")
        r = self.verify({"input_file": "in.bin",
                         "input_checksum": "sha256 " + hashlib.sha256(b"abc").hexdigest()})
        self.assertEqual(r["input"], "OK")
        self.assertEqual(r["verdict"], "PARTIAL")  # input OK, no output side

    def test_input_mismatch_fails(self):
        self.write_input("in.bin", b"abc")
        r = self.verify({"input_file": "in.bin", "input_checksum": "sha256 " + "0" * 64})
        self.assertEqual(r["input"], "MISMATCH")
        self.assertEqual(r["verdict"], "FAIL")

    def test_input_missing(self):
        r = self.verify({"input_file": "nope.bin", "input_checksum": "sha256 " + "a" * 64})
        self.assertEqual(r["input"], "MISSING")
        self.assertNotEqual(r["verdict"], "FAIL")

    def test_input_non_sha_checksum_skips(self):
        self.write_input("in.bin", b"abc")
        r = self.verify({"input_file": "in.bin", "input_checksum": "crc32 deadbeef"})
        self.assertEqual(r["input"], "SKIP")

    def test_input_resolved_via_artifacts_dir(self):
        extra = os.path.join(self.root, "arts")
        os.makedirs(extra)
        with open(os.path.join(extra, "a.bin"), "wb") as f:
            f.write(b"xyz")
        r = self.verify({"input_file": "a.bin",
                         "input_checksum": "sha256 " + hashlib.sha256(b"xyz").hexdigest()},
                        artifacts_dir=extra)
        self.assertEqual(r["input"], "OK")

    # ---- output reproduction ----
    def test_output_free_form_digest_skips(self):
        r = self.verify({"command": "python3 src/echo_fixed.py",
                         "output_digest": "literal counts: foo=1"}, run=True)
        self.assertEqual(r["output"], "SKIP")

    def test_output_not_run_without_flag(self):
        r = self.verify({"command": "python3 src/echo_fixed.py",
                         "output_digest": "sha256:" + FIXED_SHA}, run=False)
        self.assertEqual(r["output"], "NOT-RUN")

    def test_output_match_on_run(self):
        r = self.verify({"command": "python3 src/echo_fixed.py",
                         "output_digest": "sha256:" + FIXED_SHA}, run=True)
        self.assertEqual(r["output"], "MATCH")
        self.assertEqual(r["verdict"], "PARTIAL")  # output MATCH, no input side

    def test_output_mismatch_fails(self):
        r = self.verify({"command": "python3 src/echo_fixed.py",
                         "output_digest": "sha256:" + "b" * 64}, run=True)
        self.assertEqual(r["output"], "MISMATCH")
        self.assertEqual(r["verdict"], "FAIL")

    def test_pass_when_both_sides_check(self):
        self.write_input("in.bin", b"abc")
        r = self.verify({"input_file": "in.bin",
                         "input_checksum": "sha256 " + hashlib.sha256(b"abc").hexdigest(),
                         "command": "python3 src/echo_fixed.py",
                         "output_digest": "sha256:" + FIXED_SHA}, run=True)
        self.assertEqual(r["verdict"], "PASS")

    # ---- command safety / allowlist ----
    def test_shell_metacharacters_rejected(self):
        r = self.verify({"command": "python3 src/echo_fixed.py | tee x",
                         "output_digest": "sha256:" + FIXED_SHA}, run=True)
        self.assertEqual(r["output"], "SKIP")
        self.assertTrue(any("shell features" in d for d in r["detail"]))

    def test_disallowed_tool_rejected(self):
        r = self.verify({"command": "rm -rf src",
                         "output_digest": "sha256:" + FIXED_SHA}, run=True)
        self.assertEqual(r["output"], "SKIP")
        # src/ must still be there -- nothing was executed
        self.assertTrue(os.path.isdir(os.path.join(self.root, "src")))

    def test_python_script_outside_repo_tools_rejected(self):
        outside = os.path.join(self.tmp.name, "evil.py")  # not under src/ or local/agents/tools
        with open(outside, "w") as f:
            f.write("print('x')\n")
        r = self.verify({"command": "python3 %s" % outside,
                         "output_digest": "sha256:" + FIXED_SHA}, run=True)
        self.assertEqual(r["output"], "SKIP")

    def test_no_evidence_is_skip(self):
        fid = facts.add_fact(self.conn, "s", "b", self.tid, "explorer")
        r = facts.verify_evidence(self.conn, fid, self.root)
        self.assertEqual(r["verdict"], "SKIP")

    def test_unknown_fact_raises(self):
        with self.assertRaises(ValueError):
            facts.verify_evidence(self.conn, 99999, self.root)

    # ---- CLI smoke ----
    def test_cli_reports_and_exit_code(self):
        fid = self.fact({"input_file": "in.bin", "input_checksum": "sha256 " + "0" * 64})
        self.write_input("in.bin", b"abc")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = facts.main(["--db", self.db, "verify-evidence", "--fact", str(fid),
                             "--repo-root", self.root])
        self.assertEqual(rc, 1)  # MISMATCH -> FAIL -> exit 1
        self.assertIn("verdict: FAIL", out.getvalue())


if __name__ == "__main__":
    unittest.main()
