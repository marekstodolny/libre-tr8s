#!/usr/bin/env python3
"""
update_container.py -- unpack, inspect, verify and repack the Roland TR-8S update
container (TR8S_UP.bin). stdlib only.

    python3 -I src/formats/update-container/update_container.py info    artifacts/src/firmware/<ver>/TR8S_UP.bin
    python3 -I src/formats/update-container/update_container.py unpack  artifacts/src/firmware/<ver>/TR8S_UP.bin  work/up
    python3 -I src/formats/update-container/update_container.py verify  artifacts/src/firmware/<ver>/TR8S_UP.bin
    python3 -I src/formats/update-container/update_container.py repack  work/up  out/TR8S_UP.bin

The container is a plain GNU tar (blocking factor 20, no outer crypto) holding
two members:

    ./_tmp/rpg42_m0c0a_up.bin    App1_Main -- main CPU program, encrypted
                                 payload. Kept BYTE-IDENTICAL on repack: the
                                 0x50 header word and the trailer check word are
                                 checks over the DECRYPTED plaintext and cannot
                                 be recomputed without the device key, so the
                                 original encrypted payload + header + trailer
                                 are preserved verbatim.
    ./_tmp/rpg42_init_param.bin  INIT preset/kit/pattern data -- NOT encrypted,
                                 freely editable and fully repackable today.

`unpack` writes a manifest (update_container.json) that records member order and the
original 512-byte tar headers verbatim, so `repack` reproduces a byte-identical
container when members are unchanged, and a valid container (headers + GNU tar
checksums + blocking/padding rebuilt) when a member's size has changed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys

TAR_BLOCK = 512
TAR_BLOCKING = 10240          # GNU tar default blocking factor 20 (20 * 512)
MANIFEST = "update_container.json"

APP1_MAGIC = b"App1_Main"
INIT_MAGIC = b"INIT"
APP1_HDR = 0x60               # clear header size
APP1_TRAILER = 0x40           # clear trailer size


def say(*a):
    print(*a, file=sys.stderr)


# ---------------------------------------------------------------------------
# GNU tar (headers are preserved verbatim so a rebuild is byte-exact)
# ---------------------------------------------------------------------------

def tar_checksum(h: bytes) -> int:
    """Standard tar header checksum: chksum field (148..156) counted as spaces."""
    return sum(h[:148]) + 8 * 0x20 + sum(h[156:])


def tar_members(raw: bytes) -> list[dict]:
    out, off = [], 0
    while off + TAR_BLOCK <= len(raw):
        h = raw[off:off + TAR_BLOCK]
        if not any(h):                       # first all-zero block ends the archive
            break
        size = int(h[124:135].split(b"\0")[0].strip() or b"0", 8)
        chk_field = h[148:156]
        chk = int(chk_field.split(b"\0")[0].strip() or b"0", 8)
        if chk != tar_checksum(h):
            raise ValueError(f"tar header at {off:#x}: bad checksum "
                             f"(stored {chk:#o}, computed {tar_checksum(h):#o})")
        data = raw[off + TAR_BLOCK:off + TAR_BLOCK + size]
        if len(data) != size:
            raise ValueError(f"tar member at {off:#x}: truncated data")
        out.append({"name": h[:100].split(b"\0")[0].decode("ascii", "replace"),
                    "header": h, "data": data})
        off += TAR_BLOCK + (size + TAR_BLOCK - 1) // TAR_BLOCK * TAR_BLOCK
    return out


def tar_build(members: list[dict]) -> bytes:
    """Rebuild a GNU tar. Each member's original 512-byte header is reused as a
    template; only the size (124..136) and checksum (148..156) fields are
    rewritten, so an unchanged member reproduces its original bytes exactly."""
    out = bytearray()
    for m in members:
        h = bytearray(m["header"])
        h[124:136] = b"%011o\0" % len(m["data"])
        h[148:156] = b"        "
        h[148:156] = b"%06o\0 " % tar_checksum(bytes(h))
        out += h + m["data"] + b"\0" * (-len(m["data"]) % TAR_BLOCK)
    out += b"\0" * (TAR_BLOCK * 2)                 # two zero blocks = end marker
    out += b"\0" * (-len(out) % TAR_BLOCKING)      # pad to blocking factor 20
    return bytes(out)


# ---------------------------------------------------------------------------
# App1_Main (encrypted main program) header / trailer
# ---------------------------------------------------------------------------

def parse_app1(data: bytes) -> dict:
    """0x60 clear header + encrypted payload + 0x40 clear trailer."""
    if not data.startswith(APP1_MAGIC):
        raise ValueError("not an App1_Main file")
    payload = struct.unpack_from("<I", data, 0x44)[0]
    trailer = data[APP1_HDR + payload:]
    if len(trailer) != APP1_TRAILER:
        raise ValueError(f"App1_Main: trailer is {len(trailer):#x} bytes, "
                         f"expected {APP1_TRAILER:#x} "
                         f"(file {len(data):#x}, payload {payload:#x})")
    return {
        "name": data[:16].split(b"\0")[0].decode("ascii", "replace"),
        "build_date": data[0x10:0x20].split(b"\0")[0].decode("ascii", "replace"),
        "tool_ver": data[0x20:0x28].split(b"\0")[0].decode("ascii", "replace"),
        "load": struct.unpack_from("<I", data, 0x28)[0],
        "w_field_30": struct.unpack_from("<I", data, 0x30)[0],
        "w_field_40": struct.unpack_from("<I", data, 0x40)[0],   # == w_src per spec
        "w_src": struct.unpack_from("<I", data, 0x40)[0],
        "payload_size": payload,
        "w_dst": struct.unpack_from("<I", data, 0x48)[0],
        "check_50": struct.unpack_from("<I", data, 0x50)[0],     # plaintext check
        "crypto_ctrl": struct.unpack_from("<I", data, 0x54)[0],  
        "header_size": APP1_HDR,
        "trailer_size": len(trailer),
        "trailer_check": struct.unpack_from("<I", trailer, 0x0C)[0],  # after 12 zero bytes
        "trailer_text": trailer[0x10:].split(b"\0")[0].decode("ascii", "replace"),
        "trailer_hex": trailer.hex(),
        "file_size": len(data),
        "payload_sha256": hashlib.sha256(data[APP1_HDR:APP1_HDR + payload]).hexdigest(),
    }


def parse_init(data: bytes) -> dict:
    return {
        "magic": data[:4].decode("ascii", "replace"),
        "is_init": data.startswith(INIT_MAGIC),
        "size": len(data),
        "version_word": struct.unpack_from("<I", data, 4)[0] if len(data) >= 8 else None,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def _classify(data: bytes) -> str:
    if data.startswith(APP1_MAGIC):
        return "app1"
    if data.startswith(INIT_MAGIC):
        return "init"
    return "raw"


def cmd_info(args) -> int:
    raw = open(args.up, "rb").read()
    print(f"container: {args.up}")
    print(f"  size {len(raw)} bytes  sha256 {hashlib.sha256(raw).hexdigest()}")
    print(f"  GNU tar, blocking factor {TAR_BLOCKING // TAR_BLOCK} "
          f"({'aligned' if len(raw) % TAR_BLOCKING == 0 else 'NOT aligned'})")
    members = tar_members(raw)
    print(f"  {len(members)} members:")
    for m in members:
        d = m["data"]
        print(f"\n  * {m['name']}  ({len(d)} bytes, sha256 {hashlib.sha256(d).hexdigest()[:16]})")
        kind = _classify(d)
        if kind == "app1":
            o = parse_app1(d)
            print(f"      App1_Main '{o['name']}'  built {o['build_date']}  tool {o['tool_ver']}")
            print(f"      load            {o['load']:#010x}")
            print(f"      payload_size    {o['payload_size']:#x} ({o['payload_size']} bytes, encrypted)")
            print(f"      w_src (0x40)    {o['w_src']:#010x}")
            print(f"      w_dst (0x48)    {o['w_dst']:#010x}")
            print(f"      check_50        {o['check_50']:#010x}   (plaintext check; not recomputable here)")
            print(f"      crypto_ctrl     {o['crypto_ctrl']:#010x}")
            print(f"      trailer check   {o['trailer_check']:#010x}   (plaintext check)")
            print(f"      trailer text    {o['trailer_text']!r}")
            print(f"      payload sha256  {o['payload_sha256']}")
        elif kind == "init":
            i = parse_init(d)
            print(f"      INIT preset data (unencrypted)  magic {i['magic']!r}  "
                  f"version_word {i['version_word']:#x}  size {i['size']} bytes")
        else:
            print(f"      (unrecognized member)")
    return 0


def cmd_unpack(args) -> int:
    raw = open(args.up, "rb").read()
    os.makedirs(args.dir, exist_ok=True)
    manifest = {
        "format": "update-container/1",
        "source": os.path.basename(args.up),
        "source_size": len(raw),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "tar_block": TAR_BLOCK,
        "tar_blocking": TAR_BLOCKING,
        "members": [],
    }
    members = tar_members(raw)
    for m in members:
        d = m["data"]
        local = os.path.basename(m["name"])          # e.g. rpg42_m0c0a_up.bin
        with open(os.path.join(args.dir, local), "wb") as fh:
            fh.write(d)
        ent = {
            "name": m["name"],                        # tar member path, e.g. ./_tmp/...
            "file": local,                            # local file written here
            "kind": _classify(d),
            "size": len(d),
            "sha256": hashlib.sha256(d).hexdigest(),
            "header": m["header"].hex(),              # original 512-byte tar header, verbatim
        }
        manifest["members"].append(ent)
    with open(os.path.join(args.dir, MANIFEST), "w") as fh:
        json.dump(manifest, fh, indent=1)
    say(f"unpacked {len(members)} members into {args.dir} (+ {MANIFEST})")
    for m in members:
        say(f"  {os.path.basename(m['name'])}  {len(m['data'])} bytes")
    return 0


def _build_from_dir(path: str) -> bytes:
    with open(os.path.join(path, MANIFEST)) as fh:
        man = json.load(fh)
    members = []
    for ent in man["members"]:
        data = open(os.path.join(path, ent["file"]), "rb").read()
        members.append({"name": ent["name"],
                        "header": bytes.fromhex(ent["header"]),
                        "data": data})
    return tar_build(members)


def cmd_repack(args) -> int:
    out = _build_from_dir(args.dir)
    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "wb") as fh:
        fh.write(out)
    say(f"wrote {args.output} ({len(out)} bytes, sha256 {hashlib.sha256(out).hexdigest()})")
    return 0


def cmd_verify(args) -> int:
    import tempfile
    raw = open(args.up, "rb").read()
    with tempfile.TemporaryDirectory() as td:
        class A:
            up, dir = args.up, td
        cmd_unpack(A)
        rebuilt = _build_from_dir(td)
    ok = rebuilt == raw
    if ok:
        say(f"OK   {args.up}: rebuild is BYTE-IDENTICAL "
            f"({len(raw)} bytes, sha256 {hashlib.sha256(raw).hexdigest()[:16]})")
    else:
        say(f"FAIL {args.up}: rebuild differs "
            f"(orig {len(raw)} vs rebuilt {len(rebuilt)} bytes)")
        n = min(len(raw), len(rebuilt))
        for i in range(n):
            if raw[i] != rebuilt[i]:
                say(f"     first difference at offset {i:#x}: "
                    f"orig {raw[i]:#04x} vs rebuilt {rebuilt[i]:#04x}")
                break
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info", help="print tar members, App1 header/trailer, INIT magic")
    p.add_argument("up"); p.set_defaults(func=cmd_info)
    p = sub.add_parser("unpack", help="extract members + manifest into a dir")
    p.add_argument("up"); p.add_argument("dir"); p.set_defaults(func=cmd_unpack)
    p = sub.add_parser("verify", help="unpack + repack and assert byte-identical")
    p.add_argument("up"); p.set_defaults(func=cmd_verify)
    p = sub.add_parser("repack", help="rebuild TR8S_UP.bin from an unpacked dir")
    p.add_argument("dir"); p.add_argument("output"); p.set_defaults(func=cmd_repack)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
