#!/usr/bin/env python3
"""build.py -- compose a CFW build (target x feature) and patch a decrypted image.

    build.py <build.json> <decrypted_image> [--out DIR]

No crypto: in = a decrypted image you bring (BYO); out = the same image with the
feature's body placed, its hook repointed, data patches + the version boot-splash
applied, minimal-diff gated. Use tools/apply.py to also wrap the result in a
keyless container.
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "tools")
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, TOOLS)
from build_body import build_body               # noqa: E402
from plaintext_inject import plaintext_inject   # noqa: E402


def _center(s, width):
    s = s[:width]
    pad = width - len(s)
    left = pad // 2
    return " " * left + s + " " * (pad - left)


def splash_patches(version, splash, image_path):
    """Two in-place boot-splash patches from a build's version block + the target's
    splash layout: top row = project name, bottom row = '<edition> <M.m> <base>'."""
    if not version or not splash:
        return []
    base_addr = 0x60000000
    ed, base = version["edition"], version["base"]
    major, minor = version["semver"].split(".")[:2]
    with open(image_path, "rb") as f:
        stock = f.read()
    patches = []

    top_addr = int(splash["top_addr"], 0)
    top_len = int(splash["top_len"])
    top_to = _center(splash["project"], top_len).encode("ascii")
    off = top_addr - base_addr
    patches.append({"addr": f"0x{top_addr:08x}", "from": stock[off:off + top_len].hex(),
                    "to": top_to.hex(), "note": f"splash top -> '{top_to.decode()}'"})

    ver_addr = int(splash["ver_addr"], 0)
    ver_len = int(splash["ver_len"])
    buildid = f"{ed} {major}.{minor} {base}"
    ver_to = _center(buildid, ver_len).encode("ascii") + b"\x00"
    off = ver_addr - base_addr
    patches.append({"addr": f"0x{ver_addr:08x}", "from": stock[off:off + len(ver_to)].hex(),
                    "to": ver_to.hex(), "note": f"splash bottom -> '{buildid}'"})
    return patches


def build(build_json_path, image_path, out_dir=None):
    build_json_path = os.path.abspath(build_json_path)
    bj = json.load(open(build_json_path))
    target_dir = os.path.join(HERE, "targets", bj["target"])
    tgt = json.load(open(os.path.join(target_dir, "target.json")))
    features = bj["features"]
    if len(features) != 1:
        raise SystemExit("build.py: single-feature only")
    feat_dir = os.path.join(HERE, "features", features[0])
    desc = json.load(open(os.path.join(feat_dir, "feature.json")))
    cave_lo = int(desc["cave_lo"], 0)
    out_dir = out_dir or os.path.join(feat_dir, "build")

    srcs = sorted(glob.glob(os.path.join(feat_dir, "src", "*.c")))
    if not srcs:
        raise SystemExit(f"no C sources under {feat_dir}/src")
    res = build_body(srcs, cave_lo, target_dir, out_dir)
    print(f"# body: {res['size']} bytes @ 0x{cave_lo:08x}")
    # point the descriptor at the body we just built (absolute, wherever out_dir is)
    desc["body"] = dict(desc.get("body") or {}, path=res["bin_path"])

    sp = splash_patches(bj.get("version"), tgt.get("splash"), image_path)
    for p in sp:
        print(f"# splash: {p['note']}")
    desc["patches"] = desc.get("patches", []) + sp
    dec = (tgt.get("fingerprints") or {}).get("decrypted") or {}
    if dec.get("sha256"):
        desc["image_sha256"] = dec["sha256"]

    patched = plaintext_inject(desc, feat_dir, image_path, out_dir, emu_root=ROOT)
    print(f"# PATCHED {patched}")
    return patched


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("build_json")
    ap.add_argument("image", help="your decrypted App1 image (BYO)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    build(a.build_json, a.image, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
