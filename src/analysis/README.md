# analysis

Static-analysis tools and harnesses that produce what `docs/analysis/` records: scanners, cross-version comparers, loaders.

**Policy:** tools only. Never commit decompiler or disassembler output, `FUN_`/`DAT_` dumps or address tables. Inputs are BYO and results stay local; write conclusions up in your own words in `docs/`.

## Toolbox (graduated, reusable — reach for these before writing your own)

These are the committed, tested tools worth reusing — some generic (disassembly, xref), some
format-specific (PCMT records). A pipeline worker should prefer them over a new scratch tool in
`local/agents/tools/`; the manager graduates a reused scratch tool here with
`make agents-graduate TOOL=<name>` (see what is pending with `make agents-graduate-candidates`).

| tool | what it answers | usage |
|---|---|---|
| `thumb-disasm` | linear Thumb-2 disassembly with the architecture pinned (`thumbv7`) | `python3 -I src/analysis/thumb-disasm/thumb_disasm.py IMAGE BASE START END` |
| `disasm-xref` | "who references ADDR?" — direct `bl` callers, literal-pool hits, nearby literals, `adr`/`movw+movt` refs | `python3 -I src/analysis/disasm-xref/xref.py IMAGE BASE ADDR [WINDOW]` |
| `word-table` | dump a run of little-endian u32 words from an address (vector tables, pointer arrays) | `python3 -I src/analysis/word-table/word_table.py IMAGE BASE START COUNT` |
| `allrefs` | deeper "who references ADDR?" than `disasm-xref` — also counts tail branches (`b`/`b.w`) and `movw`+`movt` pointer construction, so "unreferenced" is not claimed from one scan | `python3 -I src/analysis/allrefs/allrefs.py IMAGE BASE ADDR [WINDOW]` |
| `pcmt_dump` | dump the PCMT (pcm-tone) records of a `.t8p`/`.tr8s` container with the +0x00..+0x1F field view (channel/gain/reserve) | `python3 -I src/analysis/pcmt_dump/pcmt_dump.py FILE [--limit N]` |
| `dsp-multicore-census` | packet word-order and per-field value census of the DSP microcode bank (the ISA grammar, not a program dump) | `python3 -I src/analysis/dsp-multicore-census/census.py IMAGE --reveng DIR [--test]` |
