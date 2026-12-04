# analysis

Static-analysis tools and harnesses that produce what `docs/analysis/` records: scanners, cross-version comparers, loaders.

**Policy:** tools only. Never commit decompiler or disassembler output, `FUN_`/`DAT_` dumps or address tables. Inputs are BYO and results stay local; write conclusions up in your own words in `docs/`.

## Toolbox (graduated, reusable — reach for these before writing your own)

These are the committed, tested generic tools. A pipeline worker should prefer them over a new
scratch tool in `local/agents/tools/`; graduate a reused scratch tool here with
`make agents-graduate TOOL=<name>`.

| tool | what it answers | usage |
|---|---|---|
| `thumb-disasm` | linear Thumb-2 disassembly with the architecture pinned (`thumbv7`) | `python3 -I src/analysis/thumb-disasm/thumb_disasm.py IMAGE BASE START END` |
| `disasm-xref` | "who references ADDR?" — direct `bl` callers, literal-pool hits, nearby literals, `adr`/`movw+movt` refs | `python3 -I src/analysis/disasm-xref/xref.py IMAGE BASE ADDR [WINDOW]` |
| `word-table` | dump a run of little-endian u32 words from an address (vector tables, pointer arrays) | `python3 -I src/analysis/word-table/word_table.py IMAGE BASE START COUNT` |
