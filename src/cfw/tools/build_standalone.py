#!/usr/bin/env python3
"""build_standalone.py -- compose a 100%-own STANDALONE CFW image (no Roland code).

The standalone counterpart to build.py (which injects a feature into a stock
image). Here the feature IS the whole payload: crt0_standalone (reset entry) +
the feature's C sources, linked flat at the target load address, padded to the
stock App1 payload size, optionally emulated, then wrapped as a PLAINTEXT
("control word 0") update container that the unit loads keyless.

The container is generated from scratch by standalone_pack: our own GNU tar
with a single App1_Main member and our own metadata. No update template, stock
preset member, key or crypto is used anywhere in this path.

    python3 -I src/cfw/tools/build_standalone.py src/cfw/builds/<name>/build.json

Owner flashes the result; no tool here does.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CFW = os.path.dirname(HERE)
ROOT = os.path.abspath(os.path.join(CFW, "..", ".."))
RUNTIME = os.path.join(CFW, "runtime")
CRT0 = os.path.join(RUNTIME, "crt0_standalone.s")
LINK_IN = os.path.join(RUNTIME, "standalone.ld.in")

sys.path.insert(0, HERE)
import standalone_pack  # noqa: E402

CC = "arm-none-eabi-gcc"
LD = "arm-none-eabi-ld"
OBJCOPY = "arm-none-eabi-objcopy"
CFLAGS = ["-mcpu=cortex-m7", "-mthumb", "-nostdlib", "-ffreestanding", "-Os",
          "-Wall", "-Wextra", "-fno-common"]


def run(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        raise SystemExit(f"build_standalone: command failed:\n  {' '.join(cmd)}\n{p.stdout}\n{p.stderr}")
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Build a 100%-own standalone CFW image (template-free keyless plaintext container).")
    ap.add_argument("build_json")
    a = ap.parse_args(argv)

    bj = json.load(open(a.build_json))
    build_dir = os.path.dirname(os.path.abspath(a.build_json))
    target_dir = os.path.join(CFW, "targets", bj["target"])
    tgt = json.load(open(os.path.join(target_dir, "target.json")))
    sc = tgt.get("standalone_container") or {}
    if "payload_size" not in sc:
        raise SystemExit(f"build_standalone: target {bj['target']} has no "
                         "standalone_container.payload_size fact")
    payload_size = int(sc["payload_size"], 0)
    member_name = sc.get("member_name", "./_tmp/rpg42_m0c0a_up.bin")
    build_date = bj.get("build_date", sc.get("build_date", "2026/12/21 00:00"))
    tool_version = bj.get("tool_version", sc.get("tool_version", "libre001"))

    feat_dir = os.path.join(CFW, "features", bj["feature"])
    feat = json.load(open(os.path.join(feat_dir, "feature.json")))
    if feat.get("kind") != "standalone" or bj.get("kind") != "standalone":
        raise SystemExit("build_standalone: feature/build must be kind=standalone")

    load_addr = int(feat.get("load_addr", tgt["base"]), 0)
    out = os.path.join(build_dir, "build")
    os.makedirs(out, exist_ok=True)

    # 1. compile crt0 + feature C
    defines = ["-D" + d for d in bj.get("defines", [])]
    version = bj.get("version")
    version_id = None
    if version:
        # same two-row splash convention as graft builds:
        #   top: project (target splash project, default libre-tr8s)
        #   bottom: "<edition> <major>.<minor> <base>"
        project = tgt.get("splash", {}).get("project", "libre-tr8s")
        major, minor = version["semver"].split(".")[:2]
        version_id = f"{version['edition']} {major}.{minor} {version['base']}"
        defines.append(f'-DBUILD_PROJECT="{project}"')
        defines.append(f'-DBUILD_VERSION="{version_id}"')
        print(f"# boot splash: {project} / {version_id}")
    if "trailer_text" in bj:
        trailer_text = bj["trailer_text"]
    else:
        stamp_prefix = sc.get("trailer_prefix", "")
        own_id = f"libre-tr8s {version_id}" if version_id else "libre-tr8s standalone"
        trailer_text = f"{stamp_prefix} {own_id}".strip()
    objs = []
    for i, src in enumerate([CRT0] + [os.path.join(feat_dir, s) for s in feat["src"]]):
        o = os.path.join(out, f"obj_{i}.o")
        run([CC] + CFLAGS + defines + ["-I", feat_dir, "-c", src, "-o", o])
        objs.append(o)

    # 2. link flat at load_addr (no stock symbols -- 100% own)
    link_ld = os.path.join(out, "standalone.ld")
    with open(LINK_IN) as f:
        open(link_ld, "w").write(f.read().replace("@ORIGIN@", "0x%x" % load_addr))
    elf = os.path.join(out, "image.elf")
    run([LD, "-T", link_ld] + objs + ["-o", elf])
    raw = os.path.join(out, "image.raw")
    run([OBJCOPY, "-O", "binary", "--only-section=.image", elf, raw])

    # 3. pad payload to a multiple of 8, then up to the stock App1 payload size
    # (the updater rejects an App1 member far smaller than stock; our code lives
    # at the start and halts before the zero tail).
    data = open(raw, "rb").read()
    code_len = len(data)
    data = standalone_pack.pad_payload(data, payload_size)
    payload_sha = hashlib.sha256(data).hexdigest()
    payload = os.path.join(out, "image.bin")
    open(payload, "wb").write(data)
    print(f"# payload: {code_len} B code, padded to {len(data)} B (stock App1 size) @ 0x{load_addr:08x} (entry _reset)")
    print(f"# sha256 payload {payload_sha}")

    # 4. emulate from the bootloader entry (if the feature declares an emu check)
    emu = feat.get("emu", {}).get("script")
    if bj.get("skip_emu"):
        print(f"# emu skipped ({bj.get('skip_emu_reason', 'probe build')})")
        emu = None
    if emu:
        emu_py = os.path.join(feat_dir, emu)
        venv = os.path.join(ROOT, "src", "emulator", "unicorn-py", ".venv", "bin", "python")
        py = venv if os.path.exists(venv) else sys.executable
        p = run([py, emu_py, payload, hex(load_addr)])
        print(p.stdout.strip())

    # 5. wrap in our own template-free GNU tar (single App1_Main member, our metadata)
    img_dir = os.path.join(build_dir, os.path.dirname(bj["output_image"]))
    os.makedirs(img_dir, exist_ok=True)
    container = os.path.join(build_dir, bj["output_image"])
    standalone_pack.build_update(
        data, container,
        payload_size=payload_size,
        build_date=build_date,
        tool_version=tool_version,
        trailer_text=trailer_text,
        member_name=member_name,
    )
    with open(container, "rb") as f:
        container_sha = hashlib.sha256(f.read()).hexdigest()
    print(f"# container: template-free GNU tar, one App1_Main member, no stock data")
    print(f"# metadata: date={build_date!r} tool={tool_version!r} trailer={trailer_text!r}")
    print(f"# container: {container} ({os.path.getsize(container)} bytes)")
    print(f"# sha256 {container_sha}")

    log = os.path.join(out, "build.log")
    open(log, "w").write(
        f"payload {len(data)} bytes @ 0x{load_addr:08x}\n"
        f"payload_sha256 {payload_sha}\n"
        f"container {container}\n"
        f"container_sha256 {container_sha}\n"
    )
    print("# 100%-own, plaintext (keyless). Owner flashes; no tool does.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
