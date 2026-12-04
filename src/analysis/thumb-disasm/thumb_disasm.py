#!/usr/bin/env python3
"""Disassemble a raw ARM Thumb-2 image with the architecture pinned.

Usage: thumb_disasm.py IMAGE BASE_HEX [START_HEX END_HEX]

Wraps IMAGE in a throwaway ELF at BASE (via bin2elf) and runs a disassembler with the Thumb
triple forced, over the whole image or the [START, END) window if given. This exists because a
Thumb image handed to a disassembler that auto-detects the architecture is decoded as ARM —
silently, with no error — producing confident garbage. Pinning `thumbv7` removes that failure.

Prefers `llvm-objdump`, then `arm-none-eabi-objdump`, then GNU `objdump` (which needs ARM target
support built in). stdout is normalised so it does not depend on the temp path, so the same image
and window give byte-identical output: hash it for an `output_digest`. Exit 3 if no disassembler
is found. The disassembly it prints is firmware-derived — describe it in your own words in facts;
do not paste it verbatim (see AGENTS.md / PUBLISHING-POLICY.md).
"""
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bin2elf  # noqa: E402

TRIPLE = "thumbv7-none-eabi"
FIXED = "IMAGE.elf"  # placeholder the real temp path is normalised to, for stable output


def _is_llvm(tool):
    """True for an LLVM-based objdump (incl. Apple's `objdump`, which is llvm-objdump)."""
    try:
        v = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return "LLVM" in (v.stdout + v.stderr)


def _argv(tool, elf, start, end, llvm):
    if llvm:
        a = [tool, "-d", "--triple=" + TRIPLE, "--no-show-raw-insn"]
    else:  # GNU objdump family
        a = [tool, "-d", "-m", "arm", "-M", "force-thumb"]
    if start is not None:
        a += ["--start-address=0x%x" % start, "--stop-address=0x%x" % end]
    return a + [elf]


def find_disassembler():
    for name in ("llvm-objdump", "arm-none-eabi-objdump", "objdump"):
        tool = shutil.which(name)
        if tool:
            return tool
    return None


def disassemble(image_path, base, start=None, end=None):
    """Return (stdout_text, returncode). Raises RuntimeError if no disassembler is available."""
    tool = find_disassembler()
    if tool is None:
        raise RuntimeError("no disassembler found (install llvm-objdump or arm-none-eabi-objdump)")
    llvm = _is_llvm(tool)
    with open(image_path, "rb") as f:
        data = f.read()
    with tempfile.TemporaryDirectory() as d:
        elf = os.path.join(d, FIXED)
        with open(elf, "wb") as f:
            f.write(bin2elf.build(data, base))
        proc = subprocess.run(_argv(tool, elf, start, end, llvm), capture_output=True, text=True)
        out = proc.stdout.replace(elf, FIXED)  # normalise the temp path out
    return out, proc.returncode


def main(argv):
    if len(argv) not in (2, 4):
        sys.stderr.write(__doc__)
        return 2
    image = argv[0]
    base = int(argv[1], 16)
    start = int(argv[2], 16) if len(argv) == 4 else None
    end = int(argv[3], 16) if len(argv) == 4 else None
    try:
        out, rc = disassemble(image, base, start, end)
    except RuntimeError as e:
        sys.stderr.write("thumb_disasm: %s\n" % e)
        return 3
    sys.stdout.write(out)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
