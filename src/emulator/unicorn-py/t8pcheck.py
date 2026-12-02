#!/usr/bin/env python3
"""t8pcheck.py -- one canonical reader/verifier for TR-8S `.t8p` containers.

Format: analysis/t8p_format.md and analysis/t8p_fields.md. Stdlib only.

    t8pcheck.py FILE        section table + CRC verdict; exit status 1 if any field is wrong
    t8pcheck.py --json FILE machine-readable equivalent

Checks (the first three are what the firmware's own reader verifies; +0x18 is reported but the
importer never checks it -- see tools/emu/import-path.md):
    header 0x3C  == CRC32(header[0x00:0x3C])
    header 0x38  == CRC32(concatenated 0x20-byte entries)
    entry  +0x1C == CRC32(entry[0x00:0x1C])
    entry  +0x18 == CRC32(section data)          (0 means "not computed")

This module is the single place those rules live; tools/emu/emu.py imports it instead of
carrying a third copy.
"""
from __future__ import annotations

import json
import struct
import sys
import zlib

MAGIC = b"T8P "
HDR_SIZE, ENT_SIZE = 0x40, 0x20


def parse(data):
    """Parse a .t8p image.  Raises ValueError on a bad magic or a truncated table."""
    if data[:4] != MAGIC:
        raise ValueError(f"not a T8P container (magic {data[:4]!r})")
    if len(data) < HDR_SIZE:
        raise ValueError(f"shorter than the {HDR_SIZE}-byte header ({len(data)} bytes)")
    count = struct.unpack_from("<I", data, 8)[0]
    sections, off, entries = [], HDR_SIZE, b""
    for _ in range(count):
        if off + ENT_SIZE > len(data):
            raise ValueError(f"section table truncated at 0x{off:x}")
        entry = data[off:off + ENT_SIZE]
        size, = struct.unpack_from("<I", entry, 8)
        body = data[off + ENT_SIZE:off + ENT_SIZE + size]
        sections.append({
            "tag": entry[0:4].decode("latin-1"),
            "offset": off,
            "size": size,
            "count": struct.unpack_from("<I", entry, 0x10)[0],
            "stride": struct.unpack_from("<I", entry, 0x14)[0],
            "data_crc": struct.unpack_from("<I", entry, 0x18)[0],
            "entry_crc": struct.unpack_from("<I", entry, 0x1C)[0],
            "entry": entry,
            "data": body,
            # 0 means "not computed" in this format (WAVE does that), so it is not a failure
            "data_ok": (struct.unpack_from("<I", entry, 0x18)[0] == 0
                        or (zlib.crc32(body) & 0xFFFFFFFF)
                        == struct.unpack_from("<I", entry, 0x18)[0]),
            "entry_ok": (zlib.crc32(entry[:0x1C]) & 0xFFFFFFFF)
                        == struct.unpack_from("<I", entry, 0x1C)[0],
            "truncated": len(body) != size,
        })
        entries += entry
        off += ENT_SIZE + size
    h38, h3c = struct.unpack_from("<I", data, 0x38)[0], struct.unpack_from("<I", data, 0x3C)[0]
    return {
        "data": data,
        "count": count,
        "sections": sections,
        "h38": h38,
        "h3c": h3c,
        "entries": entries,
        "h38_ok": (zlib.crc32(entries) & 0xFFFFFFFF) == h38,
        "h3c_ok": (zlib.crc32(data[:0x3C]) & 0xFFFFFFFF) == h3c,
        "end": off,
        "size_ok": off == len(data),
    }


def verify(path):
    """Parse `path` and return (ok, info).  ok means every CRC field and the extent agree."""
    info = parse(open(path, "rb").read())
    ok = (info["h38_ok"] and info["h3c_ok"] and info["size_ok"]
          and all(s["data_ok"] and s["entry_ok"] and not s["truncated"]
                  for s in info["sections"]))
    return ok, info


def report(info, out=sys.stdout):
    print(f"file {len(info['data'])} bytes  sections {info['count']}", file=out)
    print(f"header 0x38 = 0x{info['h38']:08x}  entries CRC32 "
          f"{'OK' if info['h38_ok'] else 'MISMATCH'}", file=out)
    print(f"header 0x3C = 0x{info['h3c']:08x}  header[0:0x3C] CRC32 "
          f"{'OK' if info['h3c_ok'] else 'MISMATCH'}", file=out)
    for s in info["sections"]:
        print(f"  {s['tag']:5s} @0x{s['offset']:06x} size 0x{s['size']:08x} "
              f"count {s['count']:<3d} stride 0x{s['stride']:x} "
              f"data-crc {('none' if s['data_crc'] == 0 else ('OK' if s['data_ok'] else 'MISMATCH'))} "
              f"entry-crc {'OK' if s['entry_ok'] else 'MISMATCH'}", file=out)
    print(f"end offset 0x{info['end']:x}  file size 0x{len(info['data']):x} "
          f"{'OK' if info['size_ok'] else 'MISMATCH'}", file=out)


def main(argv):
    args = [a for a in argv[1:] if a != "--json"]
    if len(args) != 1:
        print(__doc__)
        return 1
    ok, info = verify(args[0])
    if "--json" in argv:
        print(json.dumps({k: v for k, v in info.items() if k not in ("data", "entries")}
                         | {"sections": [{k: v for k, v in s.items()
                                          if k not in ("entry", "data")}
                                         for s in info["sections"]],
                            "ok": ok}, default=str, indent=2))
    else:
        report(info)
        print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
