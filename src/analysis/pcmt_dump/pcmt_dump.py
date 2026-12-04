#!/usr/bin/env python3
"""pcmt_dump.py -- dump the PCMT (pcm-tone descriptor) section of a TR-8S container.

    pcmt_dump.py FILE [--limit N]

FILE may be a `.t8p` export (`T8P ` magic) or a decompressed `.tr8s` container
(`TR8S` magic). Both use the same 0x40-byte header + 0x20-byte section entries,
so the section table is walked the same way. The `.t8p` path reuses the
committed reader `src/emulator/unicorn-py/t8pcheck.py` instead of re-parsing.

Output (stdout, deterministic):
  - one line per PCMT record, showing bytes +0x00..+0x1F and the field view
    used in docs/analysis/formats/kit-tone-pcmt-records.md;
  - a summary line with the record count, how many records are entirely zero,
    and the distinct values of the scalar fields.

Nothing is written. Use a file you own; do not commit the dump of a real one.
"""
from __future__ import annotations

import argparse
import os
import struct
import sys

# The committed .t8p reader lives in src/; locate it by walking up to the repo
# root (by committed markers) rather than counting '..' from a fixed depth, so
# this tool keeps resolving it after graduating from local/ into src/analysis/.
def _repo_root(start):
    d = os.path.abspath(start)
    while d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, "Makefile")) and \
           os.path.isdir(os.path.join(d, "src", "emulator", "unicorn-py")):
            return d
        d = os.path.dirname(d)
    raise SystemExit("repo root not found above %s" % start)


_REPO = _repo_root(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(_REPO, "src", "emulator", "unicorn-py"))


def find_pcmt(path: str):
    """Return (tag, size, count, stride, body) for the PCMT section."""
    data = open(path, "rb").read()
    if data[:4] == b"T8P ":
        import t8pcheck  # committed reader
        info = t8pcheck.parse(data)
        for s in info["sections"]:
            if s["tag"] == "PCMT":
                return s["tag"], s["size"], s["count"], s["stride"], s["data"], info
        raise SystemExit("no PCMT section")
    if data[:4] != b"TR8S":
        raise SystemExit(f"neither T8P nor TR8S (magic {data[:4]!r})")
    count = struct.unpack_from("<I", data, 8)[0]
    off = 0x40
    for _ in range(count):
        if off + 0x20 > len(data):
            raise SystemExit("section table truncated")
        tag = data[off:off + 4].decode("latin-1")
        size = struct.unpack_from("<I", data, off + 8)[0]
        n = struct.unpack_from("<I", data, off + 0x10)[0]
        stride = struct.unpack_from("<I", data, off + 0x14)[0]
        body = data[off + 0x20:off + 0x20 + size]
        if tag == "PCMT":
            return tag, size, n, stride, body, None
        off += 0x20 + size
    raise SystemExit("no PCMT section")


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--limit", type=int, default=8)
    args = ap.parse_args(argv[1:])

    tag, size, count, stride, body, _ = find_pcmt(args.file)
    print(f"file {args.file}  PCMT size 0x{size:x} count {count} stride 0x{stride:x}")
    if stride != 0x40:
        print(f"WARNING: stride 0x{stride:x} != 0x40")
    recs = [body[i * stride:(i + 1) * stride] for i in range(min(count, len(body) // stride))]

    print(" rec  +0x00..+0x1F bytes                                        "
          "addr       right      size     start  end    endmax rate  ch gn rsv")
    for i, r in enumerate(recs[:args.limit]):
        a, rt, sz, st, en, em, rate = struct.unpack_from("<7I", r, 0)
        ch, gn, rsv = struct.unpack_from("<BBH", r, 0x1C)
        print(f" {i:3d}  {r[:0x20].hex(' ')}  "
              f"{a:08x} {rt:08x} {sz:08x} {st:6d} {en:6d} {em:6d} "
              f"{rate:5d} {ch:2d} {gn:2d} {rsv:3d}")

    zero = sum(1 for r in recs if not any(r))
    chans = sorted({r[0x1C] for r in recs})
    gains = sorted({r[0x1D] for r in recs})
    rsvs = sorted({struct.unpack_from("<H", r, 0x1E)[0] for r in recs})
    print(f"summary records {len(recs)}  all-zero {zero}  channel {chans}  "
          f"gain {gains}  reserve0 {rsvs}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
