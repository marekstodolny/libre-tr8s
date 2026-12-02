#!/usr/bin/env python3
"""preset_container.py -- inspect, decode and verify the TR-8S `init_param` ("INIT") preset container.

The container is plaintext (no key involved): a 48-byte header, three identical LZSS-compressed
copies of one `TR8S` section container, zero padding and a 48-byte trailer. See
docs/analysis/formats/init-param.md for the format. Standard library only, no dependencies.

Usage:
    python3 -I preset_container.py header   <file>
    python3 -I preset_container.py decode   <file> [-o out.bin] [--stream N]
    python3 -I preset_container.py sections <file>      # section table of the decompressed container
    python3 -I preset_container.py strings  <file> [--all]
    python3 -I preset_container.py verify   <file>      # every checksum this tool can recompute

This tool reads; it does not write or repack the container. The input is your own file
(bring your own files); never commit it or its decoded output.
"""
from __future__ import annotations

import argparse
import hashlib
import struct
import sys
import zlib

N = 4096          # LZSS ring size
F = 18            # longest match
HEADER_LEN = 0x30
TRAILER_LEN = 0x30


def u32(b: bytes, o: int) -> int:
    return struct.unpack_from("<I", b, o)[0]


def crc32(b: bytes) -> int:
    return zlib.crc32(b) & 0xFFFFFFFF


# ---------------------------------------------------------------------------
# Okumura LZSS
# ---------------------------------------------------------------------------

def lzss_decompress(stream: bytes, max_out: int | None = None):
    """Return (output, bytes_consumed). Stops early at max_out bytes if given."""
    ring = bytearray(N)
    r = N - F
    out = bytearray()
    i, n = 0, len(stream)
    while i < n:
        flags = stream[i]
        i += 1
        for _ in range(8):
            if i >= n:
                break
            bit = flags & 1
            flags >>= 1
            if bit:                                   # literal
                c = stream[i]
                i += 1
                out.append(c)
                ring[r] = c
                r = (r + 1) & (N - 1)
            else:                                     # back-reference
                if i + 1 >= n:
                    i += 2
                    break
                lo, hi = stream[i], stream[i + 1]
                i += 2
                offset = lo | ((hi & 0xF0) << 4)
                length = (hi & 0x0F) + 3
                for k in range(length):
                    c = ring[(offset + k) & (N - 1)]
                    out.append(c)
                    ring[r] = c
                    r = (r + 1) & (N - 1)
            if max_out is not None and len(out) >= max_out:
                return bytes(out[:max_out]), i
    return bytes(out), i


def lzss_compress(data: bytes, chain_limit: int = 512) -> bytes:
    """Greedy longest-match encoder (hash chains, one-step lazy), the inverse of the decoder.

    Used to build test fixtures; the output is valid for the decoder, not necessarily
    byte-identical to what the manufacturer's encoder produces.
    """
    n = len(data)
    start = N - F
    out = bytearray()
    chains: dict[bytes, list[int]] = {}

    def remember(p: int) -> None:
        if p + 3 <= n:
            c = chains.setdefault(data[p:p + 3], [])
            c.append(p)
            if len(c) > 2 * N:
                del c[:len(c) - N]

    def best(i: int):
        if i + 3 > n:
            return 0, 0
        cand = chains.get(data[i:i + 3])
        if not cand:
            return 0, 0
        max_len = min(F, n - i)
        limit = i - N
        bl = bo = seen = 0
        for q in reversed(cand):
            if q < limit:
                break
            seen += 1
            if seen > chain_limit:
                break
            if bl < max_len and data[q + bl] != data[i + bl]:
                continue
            length = 0
            while length < max_len and data[q + length] == data[i + length]:
                length += 1
            if length > bl:
                bl, bo = length, (start + q) & (N - 1)
                if bl == max_len:
                    break
        return bl, bo

    i = 0
    while i < n:
        flag_pos = len(out)
        out.append(0)
        for bit in range(8):
            if i >= n:
                break
            bl, bo = best(i)
            if bl >= 3 and best(i + 1)[0] > bl:
                bl = 0
            if bl >= 3:
                out.append(bo & 0xFF)
                out.append(((bo >> 4) & 0xF0) | ((bl - 3) & 0x0F))
                for k in range(bl):
                    remember(i + k)
                i += bl
            else:
                out[flag_pos] |= 1 << bit
                out.append(data[i])
                remember(i)
                i += 1
    return bytes(out)


# ---------------------------------------------------------------------------
# INIT wrapper
# ---------------------------------------------------------------------------

def parse_header(data: bytes) -> dict:
    if data[:4] != b"INIT":
        raise ValueError("bad magic (not an INIT container)")
    return {
        "file_size": u32(data, 4),
        "comp_size": [u32(data, 8 + 4 * k) for k in range(3)],
        "uncomp_size": [u32(data, 0x14 + 4 * k) for k in range(3)],
        "reserved": data[0x20:0x30],
    }


def stream_offsets(hdr: dict) -> list[int]:
    cs = hdr["comp_size"][0]
    return [HEADER_LEN + k * cs for k in range(3)]


def decode_stream(data: bytes, which: int = 0):
    """Decompress one of the three copies. Returns (decoded, bytes_consumed, header)."""
    h = parse_header(data)
    cs = h["comp_size"][0]
    off = stream_offsets(h)[which]
    out, consumed = lzss_decompress(data[off:off + cs], max_out=h["uncomp_size"][0])
    return out, consumed, h


# ---------------------------------------------------------------------------
# decompressed TR8S container
# ---------------------------------------------------------------------------

def walk_sections(dec: bytes) -> list[dict]:
    if dec[:4] != b"TR8S":
        raise ValueError("decompressed image is not a TR8S container")
    secs = []
    pos = 0x40
    while pos + 0x20 <= len(dec):
        tag = dec[pos:pos + 4]
        if not all(32 <= c < 127 for c in tag):
            break
        dsize, count, stride = u32(dec, pos + 8), u32(dec, pos + 16), u32(dec, pos + 20)
        secs.append({
            "tag": tag.decode("latin1"), "hdr_off": pos, "data_off": pos + 0x20,
            "data_size": dsize, "count": count, "stride": stride,
            "csum": dec[pos + 24:pos + 32],
            "consistent": count * stride == dsize if stride else None,
        })
        if dsize == 0 or stride == 0 or count == 0:
            break
        pos += 0x20 + dsize
    return secs


def section_checksum(dec: bytes, sec: dict) -> bytes:
    """word1 = CRC-32 of the data; word2 = CRC-32 of the header's first 0x1C bytes with word1 in place."""
    data = dec[sec["data_off"]:sec["data_off"] + sec["data_size"]]
    w1 = crc32(data)
    hdr = bytearray(dec[sec["hdr_off"]:sec["hdr_off"] + 0x1C])
    hdr[0x18:0x1C] = struct.pack("<I", w1)
    return struct.pack("<II", w1, crc32(bytes(hdr)))


def names_in(dec: bytes, sec: dict, name_len: int = 16) -> list[str]:
    out = []
    for k in range(sec["count"]):
        o = sec["data_off"] + k * sec["stride"]
        raw = dec[o:o + name_len]
        out.append(raw.split(b"\x00")[0].rstrip(b" ").decode("latin1", "replace"))
    return out


def verify(data: bytes) -> list[tuple[str, bool, str]]:
    """Recompute every checksum this tool knows. Returns (check, ok, detail) rows."""
    rows: list[tuple[str, bool, str]] = []
    h = parse_header(data)
    cs = h["comp_size"][0]
    offs = stream_offsets(h)
    streams = [data[o:o + cs] for o in offs]
    rows.append(("INIT copies identical", len(set(streams)) == 1, f"3 x {cs} bytes"))
    rows.append(("INIT file size", h["file_size"] == len(data),
                 f"header {h['file_size']}, actual {len(data)}"))
    tr = data[-TRAILER_LEN:]
    stored, calc = u32(tr, TRAILER_LEN - 4), crc32(data[:-4])
    rows.append(("INIT trailer file CRC", stored == calc, f"stored {stored:08x}, calc {calc:08x}"))
    dec, _, _ = decode_stream(data, 0)
    rows.append(("decompressed size", len(dec) == h["uncomp_size"][0],
                 f"header {h['uncomp_size'][0]}, actual {len(dec)}"))
    secs = walk_sections(dec)
    for s in secs:
        calc_c = section_checksum(dec, s)
        rows.append((f"section {s['tag']} checksum", calc_c == s["csum"],
                     f"stored {s['csum'].hex()}, calc {calc_c.hex()}"))
    cat = b"".join(dec[s["hdr_off"]:s["hdr_off"] + 0x20] for s in secs)
    rows.append(("TR8S header word 0x38", crc32(cat) == u32(dec, 0x38), "CRC-32 of the section headers"))
    rows.append(("TR8S header word 0x3C", crc32(dec[:0x3C]) == u32(dec, 0x3C), "CRC-32 of header bytes 0..0x3C"))
    return rows


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def cmd_header(args) -> int:
    data = _read(args.file)
    h = parse_header(data)
    cs = h["comp_size"][0]
    offs = stream_offsets(h)
    print(f"actual size     {len(data)} (0x{len(data):x})")
    print(f"hdr.file_size   {h['file_size']} (0x{h['file_size']:x})")
    print(f"hdr.comp_size   {h['comp_size']}")
    print(f"hdr.uncomp_size {h['uncomp_size']}")
    print(f"reserved@0x20   {h['reserved'].hex()}")
    print(f"stream offsets  {[hex(o) for o in offs]} (each 0x{cs:x} bytes)")
    ident = len({data[o:o + cs] for o in offs}) == 1
    print(f"copies identical {ident}")
    return 0


def cmd_decode(args) -> int:
    data = _read(args.file)
    out, consumed, h = decode_stream(data, args.stream)
    print(f"decompressed {consumed} -> {len(out)} bytes (header says {h['uncomp_size'][0]})", file=sys.stderr)
    path = args.o or f"{args.file}.stream{args.stream}.dec"
    with open(path, "wb") as f:
        f.write(out)
    print(f"written {path}\nsha256 {hashlib.sha256(out).hexdigest()}", file=sys.stderr)
    return 0


def cmd_sections(args) -> int:
    dec, _, _ = decode_stream(_read(args.file), 0)
    print(f"{'tag':5s} {'hdr_off':>9s} {'data_off':>9s} {'data_size':>10s} {'count':>6s} {'stride':>7s} ok")
    for s in walk_sections(dec):
        print(f"{s['tag']:5s} 0x{s['hdr_off']:07x} 0x{s['data_off']:07x} 0x{s['data_size']:08x} "
              f"{s['count']:6d} 0x{s['stride']:05x} {'Y' if s['consistent'] else 'n'}")
    return 0


def cmd_strings(args) -> int:
    dec, _, _ = decode_stream(_read(args.file), 0)
    for s in walk_sections(dec):
        if args.all or s["tag"].strip() in ("PTN", "KIT", "TONE"):
            names = names_in(dec, s)
            named = [n for n in names if n.strip()]
            print(f"\n== {s['tag']} ({len(named)}/{len(names)} named) ==")
            for i, n in enumerate(names):
                if n.strip():
                    print(f"  [{i:4d}] {n!r}")
    return 0


def cmd_verify(args) -> int:
    rows = verify(_read(args.file))
    for name, ok, detail in rows:
        print(f"  {'OK ' if ok else 'BAD'} {name}: {detail}")
    good = all(ok for _, ok, _ in rows)
    print("VERIFY:", "all checksums reproduce" if good else "MISMATCH")
    return 0 if good else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("header", cmd_header), ("sections", cmd_sections), ("verify", cmd_verify)):
        p = sub.add_parser(name)
        p.add_argument("file")
        p.set_defaults(func=fn)
    p = sub.add_parser("decode")
    p.add_argument("file")
    p.add_argument("-o")
    p.add_argument("--stream", type=int, default=0, choices=(0, 1, 2))
    p.set_defaults(func=cmd_decode)
    p = sub.add_parser("strings")
    p.add_argument("file")
    p.add_argument("--all", action="store_true")
    p.set_defaults(func=cmd_strings)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError, struct.error) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
