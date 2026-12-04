# thumb-disasm

Disassemble a raw ARM **Thumb-2** image with the architecture pinned, so it is never silently
decoded as ARM.

The TR-8S main-CPU image is Thumb-2. A disassembler left to auto-detect the architecture decodes it
as ARM — with no error — and every instruction comes out wrong but plausible. Pinning the `thumbv7`
triple removes that whole failure mode. This tool exists because that exact mistake produced a
confidently wrong instruction trace during analysis.

## Use

```sh
python3 -I thumb_disasm.py IMAGE BASE_HEX [START_HEX END_HEX]
# whole image mapped at 0x60000000:
python3 -I thumb_disasm.py app.arm.bin 60000000
# just a window:
python3 -I thumb_disasm.py app.arm.bin 60000000 60000000 60000140
```

- `IMAGE` is a raw binary you supply (bring-your-own; nothing firmware-derived lives in this repo).
- Prefers `llvm-objdump`, then `arm-none-eabi-objdump`, then GNU `objdump` (needs ARM target support).
  Exit `3` if none is installed.
- stdout is normalised to be independent of the temporary path, so the same image and window give
  byte-identical output — hash it directly for an evidence `output_digest` (`sha256:<hex>`).

`bin2elf.py` is the helper that wraps the raw image in a minimal throwaway ELF; it writes no bytes of
the image anywhere but into that scratch ELF.

## Clean-room

These two files are our own code and contain no firmware. Their **output** is firmware-derived
disassembly: describe what it means in your own words in `docs/` and in facts — never paste the
instruction text verbatim. See `PUBLISHING-POLICY.md` and `AGENTS.md`.
