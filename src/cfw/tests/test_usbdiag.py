#!/usr/bin/env python3
"""Self-contained tests for the public usbdiag host client and standalone build.

No firmware, template, key, or hardware is needed:
  * runs the host client's offline protocol mock test (`selftest`);
  * when an ARM cross-toolchain is available, builds usbdiag from source and
    checks that the result is a valid template-free, single-member keyless
    (control-word-0) GNU tar with our own metadata and no stock INIT member.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CFW = os.path.abspath(os.path.join(HERE, ".."))
HOST = os.path.join(CFW, "host", "usbdiag_host.py")
BUILD_STANDALONE = os.path.join(CFW, "tools", "build_standalone.py")

sys.path.insert(0, os.path.join(CFW, "tools"))
import standalone_pack  # noqa: E402
import keyless_pack  # noqa: E402
uc = keyless_pack.uc


class StandalonePack(unittest.TestCase):
    def test_own_tar_member_and_metadata(self):
        payload = bytes(range(1, 65))           # 64-byte synthetic payload
        raw = standalone_pack.build_update_bytes(
            payload,
            payload_size=0x100,
            build_date="2026/12/21 00:00",
            tool_version="libre001",
            trailer_text="libre-tr8s test 0.1 cfw",
        )
        members = uc.tar_members(raw)
        self.assertEqual(len(members), 1)
        self.assertEqual(members[0]["name"], "./_tmp/rpg42_m0c0a_up.bin")
        # standard tar readers accept it too
        with tempfile.NamedTemporaryFile(suffix=".bin") as tf:
            tf.write(raw)
            tf.flush()
            with tarfile.open(tf.name, "r:") as tar:
                self.assertEqual(tar.getnames(), ["./_tmp/rpg42_m0c0a_up.bin"])
        data = members[0]["data"]
        info = uc.parse_app1(data)
        self.assertEqual(info["crypto_ctrl"], 0)
        self.assertEqual(info["payload_size"], 0x100)
        self.assertEqual(info["load"], 0x60000000)
        self.assertEqual(data[0x60:0x60 + len(payload)], payload)
        self.assertEqual(data[0x60 + len(payload):0x60 + 0x100], b"\0" * (0x100 - len(payload)))
        self.assertIn(b"libre-tr8s test 0.1 cfw", data[-0x30:])


class UsbdiagPublic(unittest.TestCase):
    def test_host_selftest(self):
        r = subprocess.run([sys.executable, "-I", HOST, "selftest"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS", r.stdout)

    def test_standalone_build_is_template_free_keyless(self):
        missing = [tool for tool in
                   ("arm-none-eabi-gcc", "arm-none-eabi-ld", "arm-none-eabi-objcopy")
                   if not shutil.which(tool)]
        if missing:
            msg = f"missing ARM toolchain: {', '.join(missing)}"
            if os.environ.get("CI"):
                self.fail(msg)
            self.skipTest(msg)
        with tempfile.TemporaryDirectory() as td:
            build_json = os.path.join(td, "build.json")
            with open(build_json, "w") as f:
                json.dump({
                    "name": "usbdiag-test",
                    "target": "tr8s-v3.00",
                    "feature": "usbdiag",
                    "kind": "standalone",
                    "version": {"edition": "usbdiag", "semver": "0.6.0", "base": "cfw"},
                    "output_image": "images/usbdiag-test.bin",
                }, f)
            r = subprocess.run(
                [sys.executable, "-I", BUILD_STANDALONE, build_json],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("template-free GNU tar", r.stdout)
            self.assertIn("100%-own, plaintext (keyless)", r.stdout)
            out = os.path.join(td, "images", "usbdiag-test.bin")
            self.assertTrue(os.path.isfile(out))
            self.assertTrue(os.path.isfile(os.path.join(td, "build", "build.log")))
            with open(out, "rb") as f:
                raw = f.read()
            members = uc.tar_members(raw)
            self.assertEqual(len(members), 1)
            self.assertEqual(members[0]["name"], "./_tmp/rpg42_m0c0a_up.bin")
            info = uc.parse_app1(members[0]["data"])
            self.assertEqual(info["crypto_ctrl"], 0)
            self.assertEqual(info["payload_size"], 0x26AFC0)
            payload = members[0]["data"][uc.APP1_HDR:uc.APP1_HDR + info["payload_size"]]
            self.assertNotEqual(payload[:32], b"\0" * 32)
            # updater-required 16-byte stamp prefix, then our own build ID
            self.assertIn(b"Roland RPG42_C0A libre-tr8s usbdiag 0.6 cfw",
                          members[0]["data"][-0x30:])
            self.assertNotIn(b"RPG42_C0AVER.3.00", members[0]["data"][-0x30:])


if __name__ == "__main__":
    unittest.main()
