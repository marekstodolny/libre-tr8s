---
title: Methodology
summary: "The working rules behind the analysis, each with the mistake that produced it, and what comparable projects on related Roland products did and did not confirm."
status: draft
sources:
  - our working rules, distilled from mistakes made during the analysis
  - read-only survey of comparable public reverse-engineering work on other Roland products
parent: Guides
nav_order: 7
---

# Methodology

These are the rules the analysis in this project follows. Each one came from a mistake that cost
real time; the reason is included so the rule can be applied rather than memorised.

## Working rules

1. **Check file bounds first.** Before claiming anything about an address, subtract the load base
   and compare with the file size. An address beyond the end of the image is memory that does not
   exist in the file. Cost: weeks spent building on a region that was never there.
2. **Read the start-up map before anything else.** The scatter-load table says what is copied
   where and what is zeroed. A module "outside the image" turned out to be 70 KB copied into fast
   memory at start-up.
3. **A different load address is not a different file.** Code that runs at one address can be stored
   at another. Look for the copy descriptor before concluding a callee is unavailable.
4. **Attribute code by its data.** Identify a routine by the string island or tables it owns, or by
   the buffer it reads and writes, not by being near another function in the call graph.
5. **Follow the data to the copy, not the API wrappers.** Knowing the file-API conventions does not
   tell you who writes what. Find the function that copies the record and the buffer it copies from.
6. **Pointer counts are not evidence of content.** A literal into the uninitialised-data range is
   usually a variable's link-time address. Check that a candidate target has file backing.
7. **Two failures mean re-test the premise.** If a patch or hypothesis fails twice, stop varying the
   implementation and write down what would have to be true for the approach to work.
8. **No hardware until the static model predicts the outcome.** State the observable result for
   success and for failure first; if both look the same, the experiment is not ready.
9. **Record the correction.** When a finding overturns a note, update the note in the same pass.
10. **Evidence per claim.** Every claim carries an address or file offset. "Probably" is written as
    probably and listed as an open question. This is the observed, inferred, unknown tagging used
    throughout these docs.
11. **Never infer a calling convention from one branch.** A single test on a result register says
    nothing about what it means. Read the callee and the call site together. Cost: a function that
    returns a file handle was read as returning a status code, and every stub built on that returned
    the wrong thing.
12. **A stub that returns a plausible value can hide the real contract.** If a stubbed call "works"
    but the caller takes an unexpected path, suspect your stub's return value before suspecting
    missing state. Log the arguments and compare with a call site that works.

Sections 3 and 4 of [Safety and recovery](safety-and-recovery.md) are the same discipline applied to
hardware.

## Related work

Other people have taken apart neighbouring Roland products. What they offer, and what to be careful
about, in order of usefulness here:

- **A patcher for the earlier TR-8.** Shows a workable shape for function-level emulation of this
  family of firmware: map the image, stub chosen functions by address, run the rest. Also shows
  modelling only what a driver proves and failing loudly on anything unmodelled. Gaps it states
  itself: no task scheduler, no real timing, no boot.
- **Work on the SYSTEM-1 and SYSTEM-8 plug-in engines.** The start-up code and the operating
  system kernel family are shared with this unit: the first bytes of the reset handler match, and
  the same kernel version strings appear at different offsets. Its DSP documentation (voice counts,
  sample rate, instruction budget) applies to those products and should **not** be carried over
  to the TR-8S; the TR-8S update contains no DSP image to check against.
- **A SysEx editor for the TR-8S.** It needs a real unit and does not emulate one. Its independently
  derived blob sizes (pattern, kit, tone, sound-source and system) match our record sizes, which is
  useful corroboration. Its claim that instrument step words keep only a velocity byte is contradicted
  by its own captured pattern, which uses the upper bytes; an editor built on that assumption would clear sub-step, flam and probability data.
- **DSP research on other models.** Useful for ideas on running original code under controlled
  callbacks, for example advancing the code until it flips its own flag. It describes other
  processors and should be read as technique, not as TR-8S facts.

Nothing from those projects is vendored here; where a fact is used, it is re-derived or
cross-checked against our own evidence.
