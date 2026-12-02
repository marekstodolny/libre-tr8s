#!/usr/bin/env python3
"""byo_check.py -- verify the init_param member of each update file you have in artifacts/.

Unpacks every artifacts/src/firmware/*/TR8S_UP.* with the update-container tool (into a
temporary directory that is removed afterwards) and runs preset_container.verify on the init_param
member. Skips with a message when you have no update files.
"""
import glob
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, HERE)
import preset_container  # noqa: E402

UNPACK = os.path.join(ROOT, "src", "formats", "update-container", "update_container.py")


def main() -> int:
    files = sorted(glob.glob(os.path.join(ROOT, "artifacts", "src", "firmware", "*", "TR8S_UP.*")))
    if not files:
        print("SKIP: no update files under artifacts/src/firmware/")
        return 0
    failed = 0
    for f in files:
        version = os.path.basename(os.path.dirname(f))
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-I", UNPACK, "unpack", f, tmp],
                               capture_output=True, text=True)
            members = glob.glob(os.path.join(tmp, "*init_param*"))
            if r.returncode != 0 or not members:
                print(f"== {version}: could not unpack an init_param member")
                failed += 1
                continue
            with open(members[0], "rb") as m:
                rows = preset_container.verify(m.read())
        bad = [name for name, ok, _ in rows if not ok]
        print(f"== {version}: {'all checksums reproduce' if not bad else 'MISMATCH ' + ', '.join(bad)}")
        failed += bool(bad)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
