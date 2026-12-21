#!/usr/bin/env python3
"""standalone_pack.py -- build a template-free keyless update container.

The standalone counterpart to keyless_pack.py's template flow: instead of
reusing a manufacturer update file for tar framing/header metadata and for the
second factory-preset member, this module writes its own GNU tar containing
one `App1_Main` member with our payload, our metadata and a control-word-0
(plaintext) clear header/trailer. No key, cipher, firmware bytes, preset data
or stock template is used.

The layout fields below are clean-room format facts (member path/offsets,
0x60 clear header, 0x40 trailer, stock App1 payload size in target.json).
"""
from __future__ import annotations

import os
import struct
import sys
import zlib

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from keyless_pack import uc  # noqa: E402  (public container parser/tar builder)

APP1_MAGIC = b"App1_Main"
APP1_HDR = 0x60
APP1_TRAILER = 0x40
TRAILER_TEXT_LEN = 0x30  # 0x40 trailer = 12 zero + 4 CRC + 48 text bytes


def _fixed_ascii(value: str, width: int, field: str) -> bytes:
    raw = value.encode("ascii")
    if len(raw) > width:
        raise ValueError(f"{field} is {len(raw)} bytes; max {width}")
    return raw.ljust(width, b"\0")


def pad_payload(payload: bytes, payload_size: int | None) -> bytes:
    """Pad the payload to payload_size (or to an 8-byte multiple if None)."""
    if payload_size is None:
        size = len(payload) + (-len(payload) % 8)
    else:
        if payload_size <= 0 or payload_size % 8:
            raise ValueError("payload_size must be a positive multiple of 8")
        if len(payload) > payload_size:
            raise ValueError(f"payload is {len(payload)} bytes; exceeds {payload_size}")
        size = payload_size
    return bytes(payload) + b"\0" * (size - len(payload))


def build_app1_member(payload: bytes, *, payload_size: int | None = None,
                      build_date: str, tool_version: str,
                      trailer_text: str) -> bytes:
    """Build one plaintext `App1_Main` member (0x60 header + payload + 0x40 trailer)."""
    padded = pad_payload(payload, payload_size)
    if len(padded) > 0xFFFFFFFF:
        raise ValueError("payload too large")
    date_b = _fixed_ascii(build_date, 16, "build_date")
    tool_b = _fixed_ascii(tool_version, 8, "tool_version")
    trail_b = _fixed_ascii(trailer_text, TRAILER_TEXT_LEN, "trailer_text")

    hdr = bytearray(APP1_HDR)
    hdr[0x00:0x10] = _fixed_ascii(APP1_MAGIC.decode("ascii"), 16, "name")
    hdr[0x10:0x20] = date_b
    hdr[0x20:0x28] = tool_b
    struct.pack_into("<I", hdr, 0x28, 0x60000000)   # load/entry address
    struct.pack_into("<I", hdr, 0x2c, 0)            # flash object id
    struct.pack_into("<I", hdr, 0x30, 0x00060040)   # first segment descriptor offset
    hdr[0x34:0x40] = b"\xff" * 12                   # observed sentinel fields
    struct.pack_into("<I", hdr, 0x40, 0x00060060)   # payload offset
    struct.pack_into("<I", hdr, 0x44, len(padded))  # payload size
    struct.pack_into("<I", hdr, 0x48, 0x60000000)   # destination
    struct.pack_into("<I", hdr, 0x4c, 0)            # segment flag: plaintext path
    struct.pack_into("<I", hdr, 0x50, zlib.crc32(padded) & 0xFFFFFFFF)
    struct.pack_into("<I", hdr, 0x54, 0)            # control word 0: plaintext
    struct.pack_into("<I", hdr, 0x58, 0)
    struct.pack_into("<I", hdr, 0x5c, 0xFFFFFFFF)

    body = bytes(hdr) + padded + b"\0" * 12
    trailer = struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF) + trail_b
    member = body + trailer
    info = uc.parse_app1(member)
    if info["crypto_ctrl"] != 0 or info["payload_size"] != len(padded):
        raise AssertionError("internal error: malformed standalone App1 member")
    return member


def build_ustar_header(name: str, size: int, *, mtime: int = 0,
                       mode: int = 0o777, uid: int = 1000, gid: int = 1000) -> bytes:
    """Build a GNU/ustar tar header for one regular file."""
    name_b = name.encode("ascii")
    if len(name_b) > 100:
        raise ValueError("tar member name too long")
    h = bytearray(512)
    h[0:len(name_b)] = name_b
    h[100:108] = b"%07o\0" % mode
    h[108:116] = b"%07o\0" % uid
    h[116:124] = b"%07o\0" % gid
    h[124:136] = b"%011o\0" % size
    h[136:148] = b"%011o\0" % mtime
    h[148:156] = b"        "
    h[156:157] = b"0"
    h[257:263] = b"ustar "
    h[263:265] = b" \0"
    h[148:156] = b"%06o\0 " % uc.tar_checksum(bytes(h))
    return bytes(h)


def build_update_bytes(payload: bytes, *, payload_size: int | None,
                       build_date: str, tool_version: str, trailer_text: str,
                       member_name: str = "./_tmp/rpg42_m0c0a_up.bin") -> bytes:
    """Return a complete single-member GNU tar update container (no INIT member)."""
    member = build_app1_member(payload, payload_size=payload_size,
                               build_date=build_date, tool_version=tool_version,
                               trailer_text=trailer_text)
    header = build_ustar_header(member_name, len(member))
    raw = uc.tar_build([{"name": member_name, "header": header, "data": member}])
    # self-check with the public parser
    members = uc.tar_members(raw)
    if len(members) != 1 or not members[0]["data"].startswith(APP1_MAGIC):
        raise AssertionError("internal error: malformed standalone update tar")
    return raw


def build_update(payload: bytes, out_path: str, **kw) -> str:
    raw = build_update_bytes(payload, **kw)
    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(raw)
    return out_path
