#!/usr/bin/env python3
"""plaintext_inject.py -- patch a DECRYPTED TR-8S App1 image with one CFW feature.

No crypto, no key, no container. In: a decrypted image the user brings (BYO).
Out: the same image with a feature's body placed in a cave, one Thumb branch
repointed to it, and optional in-place data patches applied -- gated so nothing
else changes. Optionally emulates the patched image first (feature `emu` block).

    plaintext_inject.py <feature.json> <decrypted_image> [--out DIR] [--emu-root PATH]

The feature descriptor's fields mirror the local build descriptor, minus every
crypto field. An optional `image_sha256` pins the expected input image.
"""
import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys

BASE = 0x60000000
SHT_REL = 9
R_ARM_ABS32 = 2


# ---- Thumb-2 BL/B.W codec -------------------------------------------------
def enc_bl(bl_addr, target):
    off = target - (bl_addr + 4)
    if off % 2:
        raise SystemExit(f"BL target 0x{target:08x} is not halfword aligned")
    if not (-(1 << 24) <= off < (1 << 24)):
        raise SystemExit(f"BL displacement 0x{off:x} out of +/-16MB range")
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    j1 = ((i1 ^ s) ^ 1) & 1
    j2 = ((i2 ^ s) ^ 1) & 1
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10,
                       0xD000 | (j1 << 13) | (j2 << 11) | imm11)


def enc_bw(bl_addr, target):
    hw1, hw2 = struct.unpack("<HH", enc_bl(bl_addr, target))
    hw2 = (hw2 & ~0x4000) | 0x8000     # BL(T1) -> B.W(T4)
    return struct.pack("<HH", hw1, hw2)


def dec_bl(bl_addr, raw):
    hw1, hw2 = struct.unpack("<HH", raw)
    s = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    imm11 = hw2 & 0x7FF
    i1 = ((j1 ^ 1) ^ s) & 1
    i2 = ((j2 ^ 1) ^ s) & 1
    off = (s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
    if s:
        off -= (1 << 25)
    return bl_addr + 4 + off


def elf_text(path):
    """(.text bytes, [(offset, addend)]) for R_ARM_ABS32 relocs."""
    d = open(path, "rb").read()
    if d[:4] != b"\x7fELF":
        raise SystemExit(f"{path}: not an ELF file")
    e_shoff = struct.unpack_from("<I", d, 0x20)[0]
    e_shentsize = struct.unpack_from("<H", d, 0x2E)[0]
    e_shnum = struct.unpack_from("<H", d, 0x30)[0]
    e_shstrndx = struct.unpack_from("<H", d, 0x32)[0]
    shdrs = [struct.unpack_from("<IIIIIIIIII", d, e_shoff + i * e_shentsize)
             for i in range(e_shnum)]
    strtab = d[shdrs[e_shstrndx][4]:shdrs[e_shstrndx][4] + shdrs[e_shstrndx][5]]
    text_i = next((i for i, sh in enumerate(shdrs)
                   if strtab[sh[0]:].split(b"\x00", 1)[0] == b".text"), None)
    if text_i is None:
        raise SystemExit(f"{path}: no .text section")
    text = bytearray(d[shdrs[text_i][4]:shdrs[text_i][4] + shdrs[text_i][5]])
    relocs = []
    for sh in shdrs:
        if sh[1] != SHT_REL or sh[7] != text_i:
            continue
        body = d[sh[4]:sh[4] + sh[5]]
        for off in range(0, len(body), 8):
            r_offset, r_info = struct.unpack_from("<II", body, off)
            if (r_info & 0xFF) != R_ARM_ABS32:
                raise SystemExit(f"unexpected relocation type {r_info & 0xFF}")
            relocs.append((r_offset, struct.unpack_from("<I", text, r_offset)[0]))
    return bytes(text), relocs


def align(n, a=4):
    return (n + a - 1) & ~(a - 1)


def as_int(v):
    return int(v, 0) if isinstance(v, str) else int(v)


def _resolve(p, base):
    p = os.path.expanduser(p)
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))


# ---- the injector ---------------------------------------------------------
def plaintext_inject(desc, desc_dir, plain_path, out_dir, emu_root=None, log=print):
    """Place desc's body + repoint its hook + apply data patches in the decrypted
    image at plain_path; write and return the patched image path. Fail-closed."""
    name = desc["name"]
    hook_addr = as_int(desc["hook_addr"])
    hook_orig = as_int(desc["hook_orig_target"])
    cave_lo = as_int(desc["cave_lo"])
    cave_hi = as_int(desc["cave_hi"])
    body_desc = desc.get("body") or {}
    if body_desc.get("kind", "flat") != "flat":
        raise SystemExit("plaintext_inject supports only body.kind == 'flat'")
    os.makedirs(out_dir, exist_ok=True)

    with open(plain_path, "rb") as f:
        img = bytearray(f.read())
    stock_bytes = bytes(img)

    pin = desc.get("image_sha256")
    if pin:
        actual = hashlib.sha256(stock_bytes).hexdigest()
        if actual != pin.lower():
            raise SystemExit(f"input image sha256 {actual} != pinned {pin}")
        log(f"IMAGE PIN: PASS ({actual[:16]})")

    with open(_resolve(body_desc["path"], desc_dir), "rb") as f:
        body = bytearray(f.read())
    entry = as_int(body_desc.get("entry", cave_lo))
    if entry & 1:
        raise SystemExit(f"entry 0x{entry:08x} is not halfword aligned")
    if not (cave_lo <= entry and entry + len(body) <= cave_hi):
        raise SystemExit(f"body 0x{len(body):x}B at 0x{entry:08x} leaves cave "
                         f"[0x{cave_lo:08x},0x{cave_hi:08x})")

    cave_off = entry - BASE
    if not (0 <= cave_off and cave_off + len(body) <= len(img)):
        raise SystemExit("cave is outside the image")
    if set(img[cave_off:cave_off + len(body)]) != {0}:
        raise SystemExit("cave body slot is not all-zero in the image")

    bl_off = hook_addr - BASE
    if not (0 <= bl_off <= len(img) - 4):
        raise SystemExit("hook address is outside the image")
    hook_kind = desc.get("hook_kind", "bl").lower()
    if hook_kind not in ("bl", "bw"):
        raise SystemExit(f"hook_kind must be 'bl' or 'bw', not {hook_kind!r}")
    enc = enc_bl if hook_kind == "bl" else enc_bw
    old_bl = bytes(img[bl_off:bl_off + 4])
    if dec_bl(hook_addr, old_bl) != hook_orig:
        raise SystemExit(f"branch at 0x{hook_addr:08x} decodes to "
                         f"0x{dec_bl(hook_addr, old_bl):08x}, expected 0x{hook_orig:08x}")
    if enc(hook_addr, hook_orig) != old_bl:
        raise SystemExit(f"{hook_kind} encoder does not reproduce the stock instruction")

    img[cave_off:cave_off + len(body)] = body
    new_bl = enc(hook_addr, entry)
    img[bl_off:bl_off + 4] = new_bl
    if dec_bl(hook_addr, new_bl) != entry:
        raise SystemExit("new branch does not decode back to the entry")

    # optional in-place data patches (same-length, verify-then-write)
    patch_set = set()
    for pi_, pch in enumerate(desc.get("patches", [])):
        paddr = as_int(pch["addr"])
        frm = bytes.fromhex(pch["from"])
        to = bytes.fromhex(pch["to"])
        if len(frm) != len(to):
            raise SystemExit(f"patch {pi_}: from/to differ in length")
        poff = paddr - BASE
        if not (0 <= poff and poff + len(frm) <= len(img)):
            raise SystemExit(f"patch {pi_}: 0x{paddr:08x} outside the image")
        if bytes(img[poff:poff + len(frm)]) != frm:
            raise SystemExit(f"patch {pi_}: bytes at 0x{paddr:08x} do not match 'from'")
        img[poff:poff + len(to)] = to
        patch_set |= set(range(poff, poff + len(to)))
        log(f"patch {pi_}: 0x{paddr:08x} {pch['from']} -> {pch['to']}")

    patched = bytes(img)
    diffs = [i for i in range(len(patched)) if patched[i] != stock_bytes[i]]
    cave_set = set(range(cave_off, cave_off + len(body)))
    bl_set = set(range(bl_off, bl_off + 4))
    outside = [o for o in diffs if o not in cave_set and o not in bl_set and o not in patch_set]
    if outside:
        raise SystemExit(f"{len(outside)} bytes differ outside cave+BL+patches; "
                         f"first at 0x{outside[0]:x}")
    if bytes(img[cave_off:cave_off + len(body)]) != bytes(body):
        raise SystemExit("cave body readback mismatch")
    log(f"MINIMAL-DIFF GATE: PASS ({len(diffs)} bytes: cave {len(cave_set & set(diffs))}, "
        f"BL {len(bl_set & set(diffs))}, patches {len(patch_set & set(diffs))}; 0 outside)")

    patched_path = os.path.join(out_dir, f"app.{name}.bin")
    open(patched_path, "wb").write(patched)
    log(f"patched sha256 {hashlib.sha256(patched).hexdigest()}  -> {patched_path}")

    emu = desc.get("emu")
    if emu and emu_root:
        emu_script = _resolve(emu["script"], desc_dir)
        venv = os.path.join(emu_root, "src/emulator/unicorn-py/.venv/bin/python")
        pyrun = venv if os.access(venv, os.X_OK) else sys.executable
        env = dict(os.environ)
        env["TR8S_EMU"] = os.path.join(emu_root, "src/emulator/unicorn-py")
        env.update({k: str(v) for k, v in emu.get("env", {}).items()})
        log(f"# emulate (patched image): {os.path.basename(emu_script)}")
        p = subprocess.run([pyrun, "-I", emu_script, patched_path, emu.get("profile", "auto")],
                           capture_output=True, text=True, env=env)
        sys.stdout.write(p.stdout)
        if p.returncode != 0 or p.stdout.strip().splitlines()[-1:] != ["PASS"]:
            raise SystemExit("emulator profile did not print PASS")
        log("EMULATE: PASS")

    return patched_path


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("feature", help="feature.json (or a merged descriptor)")
    ap.add_argument("image", help="decrypted App1 image (BYO)")
    ap.add_argument("--out", default=None, help="output dir (default: alongside feature)")
    ap.add_argument("--emu-root", default=None, help="repo root, to enable the emu step")
    a = ap.parse_args(argv)
    desc_dir = os.path.dirname(os.path.abspath(a.feature))
    desc = json.load(open(a.feature))
    out_dir = a.out or os.path.join(desc_dir, "build")
    patched = plaintext_inject(desc, desc_dir, a.image, out_dir, emu_root=a.emu_root)
    print(patched)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
