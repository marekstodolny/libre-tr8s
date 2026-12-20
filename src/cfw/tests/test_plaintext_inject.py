#!/usr/bin/env python3
"""Self-contained tests for the plaintext injector. No firmware, no key:
a synthetic in-memory image + a stub body blob exercise place/repoint/patch and
every fail-closed gate."""
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import plaintext_inject as pi  # noqa: E402

BASE = 0x60000000
HOOK = 0x60001000
HOOK_ORIG = 0x60002000
CAVE_LO = 0x60010000
CAVE_HI = 0x60010100
PATCH_ADDR = 0x60000100
IMG_SIZE = 0x20000
BODY = b"\xAA\xBB\xCC\xDD"


def make_image(cave_zero=True, good_bl=True):
    img = bytearray(IMG_SIZE)
    img[PATCH_ADDR - BASE:PATCH_ADDR - BASE + 4] = b"OLD!"
    bl = pi.enc_bl(HOOK, HOOK_ORIG) if good_bl else b"\x00\x00\x00\x00"
    img[HOOK - BASE:HOOK - BASE + 4] = bl
    if not cave_zero:
        img[CAVE_LO - BASE] = 0x01
    return bytes(img)


def descriptor(sha=None):
    d = {
        "name": "t",
        "hook_addr": HOOK, "hook_orig_target": HOOK_ORIG,
        "cave_lo": CAVE_LO, "cave_hi": CAVE_HI,
        "body": {"kind": "flat", "path": "body.bin", "entry": CAVE_LO},
        "patches": [{"addr": PATCH_ADDR, "from": b"OLD!".hex(), "to": b"NEW!".hex()}],
    }
    if sha:
        d["image_sha256"] = sha
    return d


class PlaintextInject(unittest.TestCase):
    def _run(self, img, desc):
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "body.bin"), "wb") as f:
                f.write(BODY)
            plain = os.path.join(td, "plain.bin")
            with open(plain, "wb") as f:
                f.write(img)
            out = pi.plaintext_inject(desc, td, plain, td, log=lambda *a: None)
            with open(out, "rb") as f:
                return f.read()

    def test_places_repoints_patches(self):
        img = make_image()
        sha = hashlib.sha256(img).hexdigest()
        patched = self._run(img, descriptor(sha))
        # body placed
        self.assertEqual(patched[CAVE_LO - BASE:CAVE_LO - BASE + 4], BODY)
        # BL repointed to the cave entry
        self.assertEqual(pi.dec_bl(HOOK, patched[HOOK - BASE:HOOK - BASE + 4]), CAVE_LO)
        # data patch applied
        self.assertEqual(patched[PATCH_ADDR - BASE:PATCH_ADDR - BASE + 4], b"NEW!")
        # nothing else changed
        diffs = [i for i in range(IMG_SIZE) if patched[i] != img[i]]
        allowed = set(range(CAVE_LO - BASE, CAVE_LO - BASE + len(BODY)))
        allowed |= set(range(HOOK - BASE, HOOK - BASE + 4))
        allowed |= set(range(PATCH_ADDR - BASE, PATCH_ADDR - BASE + 4))
        self.assertTrue(set(diffs) <= allowed, f"unexpected diffs: {set(diffs) - allowed}")

    def test_nonzero_cave_rejected(self):
        img = make_image(cave_zero=False)
        with self.assertRaises(SystemExit):
            self._run(img, descriptor(hashlib.sha256(img).hexdigest()))

    def test_wrong_sha_rejected(self):
        img = make_image()
        with self.assertRaises(SystemExit):
            self._run(img, descriptor("00" * 32))

    def test_bad_hook_rejected(self):
        img = make_image(good_bl=False)
        with self.assertRaises(SystemExit):
            self._run(img, descriptor(hashlib.sha256(img).hexdigest()))


if __name__ == "__main__":
    unittest.main()
