#!/usr/bin/env python3
"""keyless_pack.py -- wrap a plaintext App1 image in a "control-word-0" container.

A TR-8S App1 image whose crypto_ctrl (header 0x54) marks it NOT encrypted is
loaded verbatim, so a plaintext container flashes WITHOUT the 3DES key. No key is
used or needed anywhere in here -- that is the whole point.

    keyless_pack.py --plain <image> --template <update_file> --out <keyless_up>

Uses only the public container tool (src/formats/update-container) for the tar
framing and the App1 header layout; no crypto module is imported.
"""
import argparse
import importlib.util
import os
import struct
import sys
import tempfile
import zlib

_HERE = os.path.dirname(os.path.abspath(__file__))


def _repo_root(d):
    # the repo root is the one that holds src/formats/update-container (src/cfw
    # also has a Makefile, so the Makefile marker alone is ambiguous).
    while d != "/" and not os.path.isdir(
            os.path.join(d, "src", "formats", "update-container")):
        d = os.path.dirname(d)
    return d


def _load_update_container():
    tool = os.path.join(_repo_root(_HERE), "src", "formats", "update-container",
                        "update_container.py")
    spec = importlib.util.spec_from_file_location("update_container", tool)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uc = _load_update_container()


def build_keyless_member(plain: bytes, template_member: bytes) -> bytes:
    """Rebuild an App1_Main member with `plain` as a verbatim plaintext payload and
    crypto_ctrl cleared to 0. Header/trailer layout copied from template_member."""
    if len(plain) % 8:
        raise ValueError("plaintext length must be a multiple of 8")
    info = uc.parse_app1(template_member)
    hdr = bytearray(template_member[:uc.APP1_HDR])
    struct.pack_into("<I", hdr, 0x44, len(plain))                       # payload length
    struct.pack_into("<I", hdr, 0x50, zlib.crc32(plain) & 0xFFFFFFFF)   # plaintext check
    struct.pack_into("<I", hdr, 0x54, 0x00000000)                      # control word 0
    body = bytes(hdr) + plain + b"\0" * 12                              # header + payload + 12 zeros
    tail = template_member[uc.APP1_HDR + info["payload_size"] + 16:]    # trailer text region
    return body + struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF) + tail


def keyless_pack(plain_path, template_path, out_path):
    """Build a full keyless update file from a plaintext image + a template update."""
    with open(plain_path, "rb") as f:
        plain = f.read()
    with tempfile.TemporaryDirectory() as td:
        uc.main(["unpack", template_path, td])
        app1_file = None
        for fn in os.listdir(td):
            p = os.path.join(td, fn)
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    if f.read(len(uc.APP1_MAGIC)) == uc.APP1_MAGIC:
                        app1_file = p
                        break
        if not app1_file:
            raise SystemExit("no App1_Main member in the template")
        with open(app1_file, "rb") as f:
            member = build_keyless_member(plain, f.read())
        # sanity: the public parser must read it as plaintext
        info = uc.parse_app1(member)
        assert info["crypto_ctrl"] == 0, "crypto_ctrl not cleared"
        assert info["payload_size"] == len(plain), "payload size mismatch"
        with open(app1_file, "wb") as f:
            f.write(member)
        uc.main(["repack", td, out_path])
    return out_path


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--plain", required=True, help="plaintext App1 image (BYO / patched)")
    ap.add_argument("--template", required=True, help="an update file for tar framing")
    ap.add_argument("--out", required=True, help="output keyless update file")
    a = ap.parse_args(argv)
    out = keyless_pack(a.plain, a.template, a.out)
    with open(out, "rb") as f:
        n = len(f.read())
    print(f"keyless container -> {out} ({n} bytes, control-word-0 plaintext, no key)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
