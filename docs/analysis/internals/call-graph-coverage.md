---
title: Call graph coverage
summary: "How much of the application's call graph is visible to a static scan, why a third of the functions show no callers, and why that does not mean they are dead code."
status: draft
sources:
  - our function-extent recovery over the v3.00 application image
parent: Internals
grand_parent: Analysis
nav_order: 14
---

# Call graph coverage

The application image is not one program with a tidy call graph. It is a component layer reached
largely through object virtual calls, so a static scan finds many functions that nothing appears to
call. This page records the numbers and what they mean for anyone reading or patching the image.

## Method (v3.00)

1. Recover function extents from prologues, direct calls, and verified branch targets.
2. Scan every instruction once and collect all branch targets: calls, plain branches and
   conditional branches.
3. A **candidate root** is an extent whose start is not a branch target anywhere in the image.

## Result (observed)

| Metric | Value |
|---|---:|
| recovered function extents | 15,470 |
| distinct branch targets | 49,340 |
| candidate roots (no incoming edge) | 5,460 |
| share of all extents | 35.3% |
| root size, median | 44 bytes |
| root size, largest | about 12 KB |

## Why a third of the functions have no callers

The largest roots are genuine code. Their bodies load a function pointer out of an object's
method table and call through it: ordinary C++ virtual dispatch. A call made that way leaves no
direct branch to the target, so a function can run constantly and still show zero incoming edges in
a branch scan. Sampling the largest roots confirms real function prologues and bodies.

So "no incoming edge" means "not called directly", not "dead".

## Caveats

- **The count is an upper bound.** The extent recovery can admit data that happens to decode as a
  return-terminated body, so some roots are not functions. Read a candidate before trusting it.
- Tail calls (a branch to another function) and indirect dispatch both hide edges. A call graph
  that classifies branches leaving the current extent as call edges would shrink the number.
- Much of the dispatch machinery is reached from code that this analysis never covered, so
  following call sites from a root has diminishing returns. Starting from data (strings,
  tables, vtables) is more productive; see [Methodology](../../guides/methodology.md), rule 4.

## What it is good for

- A bounded inventory of the application's entry points, with sizes, to prioritise reading.
- A measure for future work: after a vtable or dispatch table is resolved, count how many roots
  gain an incoming edge. That number shows how much of the image was invisible to the scan.
