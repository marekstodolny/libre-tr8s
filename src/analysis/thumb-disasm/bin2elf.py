#!/usr/bin/env python3
"""Wrap a raw ARM Thumb image in a minimal ELF32 so a disassembler can read it.

Usage: bin2elf.py IN.bin OUT.elf BASE_HEX

The input file is never modified; the output is a throwaway ELF with one .text section
mapped at BASE. Nothing from the image is printed; only the ELF wrapper is written. This is
our own code (an ELF container builder) and carries no firmware bytes.
"""
import struct
import sys

EM_ARM = 40
SHT_PROGBITS = 1
SHF_ALLOC = 2
SHF_EXECINSTR = 4
PT_LOAD = 1


def build(data: bytes, base: int) -> bytes:
    ehsize, phentsize, phnum = 52, 32, 1
    shentsize = 40
    # layout: ehdr | phdr | shdr[0] | shdr[.text] | shstrtab | data
    shstr = b"\0.text\0.shstrtab\0"
    shstr_off = ehsize + phentsize * phnum + shentsize * 3
    text_off = shstr_off + len(shstr)

    ehdr = struct.pack(
        "<16sHHIIIIIHHHHHH",
        b"\x7fELF\x01\x01\x01\x00" + b"\x00" * 8,
        2,              # ET_EXEC
        EM_ARM,
        1,              # version
        base,           # entry
        ehsize,         # phoff
        0,              # shoff (patched below)
        0x05000000,     # e_flags: EABI5 (version 5)
        ehsize, phentsize, phnum, shentsize, 3, 2,
    )
    phdr = struct.pack(
        "<IIIIIIII",
        PT_LOAD, text_off, base, base, len(data), len(data), 5, 0x1000,
    )
    sh_null = b"\0" * shentsize
    sh_text = struct.pack(
        "<IIIIIIIIII", 1, SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, base, text_off,
        len(data), 0, 0, 4, 0,
    )
    sh_str = struct.pack(
        "<IIIIIIIIII", 7, 3, 0, 0, shstr_off, len(shstr), 0, 0, 1, 0,
    )
    out = bytearray(ehdr + phdr + sh_null + sh_text + sh_str + shstr)
    out += data
    struct.pack_into("<I", out, 32, ehsize + phentsize * phnum)  # patch shoff
    return bytes(out)


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    src, dst, base = sys.argv[1], sys.argv[2], int(sys.argv[3], 16)
    with open(src, "rb") as f:
        data = f.read()
    with open(dst, "wb") as f:
        f.write(build(data, base))
    print(f"wrote {dst}: {len(data)} bytes at 0x{base:08x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
