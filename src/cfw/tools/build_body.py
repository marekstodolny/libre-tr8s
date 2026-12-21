"""Compile a CFW feature's C + crt0 and link it to a flat binary at a fixed
origin, resolving stock functions from the target's symbol scripts.

build_body(c_sources, origin, target_dir, out_dir) -> dict with:
  bin_path    the flat binary (first byte == origin)
  elf_path    the linked ELF (for disassembly / inspection)
  size        length of the flat binary in bytes
  entry_addr  == origin (the body is entered here, in Thumb state)
"""
import json
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_RUNTIME = os.path.normpath(os.path.join(_HERE, "..", "runtime"))
_CRT0 = os.path.join(_RUNTIME, "crt0.s")
_LINK_TEMPLATE = os.path.join(_RUNTIME, "link.ld.in")

_CC = "arm-none-eabi-gcc"
_LD = "arm-none-eabi-ld"
_OBJCOPY = "arm-none-eabi-objcopy"
_CFLAGS = ["-mthumb", "-march=armv7-a", "-nostdlib", "-ffreestanding",
           "-fno-pic", "-Os", "-ffunction-sections", "-fdata-sections",
           "-I", _RUNTIME]


def _run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("command failed: %s\n%s\n%s" % (" ".join(cmd), p.stdout, p.stderr))
    return p


def _symbol_scripts(target_dir):
    tj = os.path.join(target_dir, "target.json")
    names = ["symbols.gen.ld", "symbols.hand.ld"]
    if os.path.exists(tj):
        with open(tj) as f:
            names = json.load(f).get("symbols", names)
    return [os.path.join(target_dir, n) for n in names if os.path.exists(os.path.join(target_dir, n))]


def build_body(c_sources, origin, target_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    objs = []
    # crt0
    crt0_o = os.path.join(out_dir, "crt0.o")
    _run([_CC] + _CFLAGS + ["-c", _CRT0, "-o", crt0_o])
    objs.append(crt0_o)
    # feature C
    for i, c in enumerate(c_sources):
        o = os.path.join(out_dir, "src_%d.o" % i)
        _run([_CC] + _CFLAGS + ["-c", c, "-o", o])
        objs.append(o)
    # rendered link script
    with open(_LINK_TEMPLATE) as f:
        link_txt = f.read().replace("@ORIGIN@", "0x%x" % origin)
    link_ld = os.path.join(out_dir, "link.ld")
    with open(link_ld, "w") as f:
        f.write(link_txt)
    # link to ELF
    elf = os.path.join(out_dir, "body.elf")
    ld_cmd = [_LD, "-T", link_ld]
    for s in _symbol_scripts(target_dir):
        ld_cmd += ["-T", s]
    ld_cmd += objs + ["-o", elf]
    _run(ld_cmd)
    # flat binary
    binp = os.path.join(out_dir, "body.bin")
    _run([_OBJCOPY, "-O", "binary", "--only-section=.body", elf, binp])
    size = os.path.getsize(binp)
    return {"bin_path": binp, "elf_path": elf, "size": size, "entry_addr": origin}


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: build_body.py <origin_hex> <target_dir> <out_dir> [c files via stdin? no] ")
    # minimal CLI: build_body.py <origin> <target_dir> <out_dir> expects C files on argv? keep simple:
    sys.exit("build_body is a library; call build_body(c_sources, origin, target_dir, out_dir)")
