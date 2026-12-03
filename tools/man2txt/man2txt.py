#!/usr/bin/env python3
"""man2txt.py <tar> <out.txt> — render a tar of gzipped man pages as one plain-text file.

Each page is formatted with mandoc (or man, if mandoc is missing), backspace styling removed,
and written under a '=== name ===' line so the file can be searched and split. Standard library
plus one external formatter; nothing is written outside <out.txt>.
"""
import gzip, re, shutil, subprocess, sys, tarfile, tempfile
from pathlib import Path


def formatter(path):
    if shutil.which("mandoc"):
        return ["mandoc", "-T", "utf8", "-O", "width=90", path]
    if shutil.which("man"):
        return ["man", path]
    sys.exit("man2txt: need mandoc or man")


def render(path):
    r = subprocess.run(formatter(path), capture_output=True, text=True, check=True,
                       env={"MANWIDTH": "90", "PATH": "/usr/bin:/bin"})
    return re.sub(r".\x08", "", r.stdout).rstrip() + "\n"


def main(tar_path, out_path):
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(tar_path) as tf:
        pages = []
        for m in tf.getmembers():
            if not m.isfile() or "/man" not in m.name:
                continue
            raw = tf.extractfile(m).read()
            if m.name.endswith(".gz"):
                raw = gzip.decompress(raw)
            name = Path(m.name).name.removesuffix(".gz")
            p = Path(tmp) / name
            p.write_bytes(raw)
            pages.append((name, render(str(p))))
        pages.sort(key=lambda x: x[0].lower())
        with open(out_path, "w", encoding="utf-8") as f:
            for name, text in pages:
                f.write(f"=== {name} ===\n\n{text}\n")
    print(f"man2txt: {len(pages)} pages -> {out_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
