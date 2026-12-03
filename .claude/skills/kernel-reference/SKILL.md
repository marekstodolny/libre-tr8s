---
name: kernel-reference
description: Use when you need a fact from the T-Kernel / uT-Kernel / T2EX specifications, man pages or the uT-Kernel 2.00.00 source tree in artifacts/ (API signatures, error codes, struct fields, what a kernel call does, where a symbol is defined). Forces capped lookups — locate first, read one section — so the 2.5 MB of reference text never lands in context.
---

# kernel-reference

The kernel references are big (µT spec 22k lines, man text 21k, T2EX 13k, plus ~730 source files).
Never `Read` or `cat` them whole. **Locate, then extract one bounded piece.** Everything is
BYO and gitignored; see `docs/guides/artifact-catalog.md` for what each product is and how to
make it. If a product is missing, say so and name the `make` target, don't improvise.

## Rules

1. **Start with `where`**: counts only, no text. It tells you which source to look in.
2. **Known API name → `api`**: prints one section, capped (default 80 lines). Ask for more lines
   only if the cap cut off what you need. µT-Kernel is the target: the firmware boot message says
   "micro T-Kernel", and the µT spec covers every call in the T-Kernel man set, so T-Kernel is only
   a fallback and a second edition.
3. **Unknown name or a concept → `grep`** with a small cap (default 25 hits), then `api` on the
   name you find. Refine the term instead of raising the cap.
4. **Source tree → `src`** (extended regex, capped). Read a hit with `Read` using `offset`/`limit`
   around the line, never the whole file.
5. Never print more than about 100 lines in one go. Quote the few lines you need; do not paste
   sections into docs. The spec text is TRON Forum's: summarise in your own words
   (`PUBLISHING-POLICY.md`).
6. Say which edition an answer comes from (µT 2.0 spec, T-Kernel 2.00.00 man pages, T2EX, or
   source 2.00.00). The firmware reports 2.00.01; nothing public matches that exactly, so
   treat any claim about the firmware as unverified (see `docs/analysis/open-questions.md`).

## Commands

```sh
S=.claude/skills/kernel-reference/kref.sh
$S where tk_slp_tsk                 # hit counts per source
$S api tk_cre_tsk [maxlines]        # µT spec section; falls back to the T-Kernel man page
$S grep "wakeup count" ut 20        # sources: ut (default) | tk | t2ex ; cap 3rd arg
$S src 'tk_slp_tsk' 15              # uT-Kernel 2.00.00 source tree
```

## Which source for what

| Question | Source |
|---|---|
| Signature, parameters, errors, semantics of a call the firmware family uses | `api` (µT spec, XML-derived, cleanest) |
| Cross-check an older edition (T-Kernel 2.00.00 man pages; the µT spec already documents every call they contain) | `grep ... tk` |
| File, memory-management and extension calls (T2EX) | `grep ... t2ex`; the markdown is PDF-derived, so cite pages with care |
| Where something is defined or implemented, constants, boot message | `src` |
| Page numbers to cite | the PDFs in `artifacts/src/docs/` (open one page only) |

## Is grep enough?

For this corpus, yes: lookups are by identifier, and the docs are one section per call, so
`grep` + one-section extraction is exact, free, and always current. It is weak for concept
questions ("what wakes a sleeping task?") where you don't know the name; use several synonyms,
then `api`. Ranked full-text search (SQLite FTS5) is the upgrade if that becomes common; add it
only then, as another gitignored product. Embeddings are not worth it for 2.5 MB of
identifier-keyed text.
