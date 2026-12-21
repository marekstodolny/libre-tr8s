#!/usr/bin/env python3
"""apply.py -- end-to-end, key-free: patch your decrypted image and wrap it in a
keyless (control-word-0) container you can flash.

    apply.py <build.json> <decrypted_image> <template_update_file> --out <keyless_up>

<decrypted_image>      your own decrypted App1 image (BYO; the decrypt step is
                       yours and lives outside this repo).
<template_update_file> any TR-8S update file, for the container's tar framing.

No key is used anywhere. You flash the result yourself.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CFW = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, CFW)
sys.path.insert(0, HERE)
from build import build                 # noqa: E402
from keyless_pack import keyless_pack    # noqa: E402


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("build_json")
    ap.add_argument("image", help="your decrypted App1 image (BYO)")
    ap.add_argument("template", help="an update file for the container framing")
    ap.add_argument("--out", required=True, help="output keyless update file")
    ap.add_argument("--work", default=None, help="working dir for the patched image")
    a = ap.parse_args(argv)

    patched = build(a.build_json, a.image, a.work)
    out = keyless_pack(patched, a.template, a.out)
    import hashlib
    with open(out, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    print(f"# KEYLESS {out}")
    print(f"# sha256  {sha}")
    print("# control-word-0 plaintext container — no key needed. You flash it; "
          "no tool here flashes.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
