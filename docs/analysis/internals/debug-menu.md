---
title: Debug menu
summary: "The firmware contains a hidden debug page group that no user interface path ever selects; why it is unreachable, how the page registry works, and the untested ideas for opening it."
status: draft
sources:
  - our static analysis of the v3.00 application image (page registry and its consumers)
  - one prepared experiment, not yet confirmed on hardware
parent: Internals
grand_parent: Analysis
nav_order: 12
---

# Debug menu

The v3.00 image contains pages titled for a debug menu (items for a dump and a font view, and a
test file name). A normal unit never shows them. This page records why, from static analysis only.
Everything marked hypothesis is untested. See [Page system](page-system.md) for the surrounding
page machinery.

## The page registry (observed)

All pages are entries in one table of 109 records of 16 bytes. Each record holds a pointer to a
handler slot, a 16-bit id, and two small fields. Pages are selected by **index** (0 to 108) and
never looked up by id.

- The high byte of the id is the **menu group**. Group `0x19` holds exactly ten records, indices
  93 to 102, and no other page. Those ten are the debug pages.
- The record's pointer goes to a slot inside a bank of handlers, not to a handler: one extra
  indirection.
- Two debug ids each appear twice in the table, so an id is not a unique key.

## Why nothing reaches it (observed)

- No field in a record is tested as a visibility or enable flag. The field that looks like one is
  copied on selection and never compared; it is a class marker shared with unrelated
  pseudo-pages.
- The current page index is written in only three places: reset to zero, the argument of
  go-to-page (which has one static caller), and the "back" pop from the page stack. None can
  produce an index in 93 to 102.
- No instruction anywhere in the image uses the debug ids as an immediate or loads them as a
  constant. They exist only as table data.
- The debug page's class differs from the normal settings page's class: its group builder adds a
  group titled for the debug menu, where the normal one titles it for the write function. The debug
  class has one constructor, reachable only from the factory in records 93 and 95.

So the gate is positional rather than a flag: the debug group sits in the registry and no user
action navigates into it. That also means a service key combination has no static support: a
combination would have to write the page index, and no such writer exists.

## Two things called "dump" (observed)

The image has two unrelated features that both say dump, which is easy to confuse:

- **Section dumps.** A path table in the image lists six directories on the SD card: backup,
  three dump folders (tone, pattern, kit) and two export folders (pattern, kit). The dump items
  write preset and object sections to files in the dump folders. These are the tab-separated
  tables described in [TSV export](../formats/tsv-export.md), and they are what the debug page's
  dump item produces.
- **A memory-dump screen.** A separate screen has an address range and trigger, standby and stop
  controls. It belongs to a different component, and it was never found to be reachable from the
  page registry above.

The section dumps are the practical benefit of the debug page: they are how the parameter tables
used in these docs were obtained.

An earlier attempt to use the dump machinery by changing the dump descriptor table (a pointer or
size field) hung the unit at power-on in all three variants tried. That table is consumed during
boot; see [Open questions](../open-questions.md).

## Untested ideas (hypotheses)

| Idea | Cost | Notes |
|---|---|---|
| Point the settings screen's page factory slot at the debug factory | one 32-bit data word | cheapest; data only, and the slot is read only when that page is entered |
| Make the reset write index 93 instead of 0 | two bytes plus a small code cave | larger change |
| Re-target the page-open path | larger | the boot enumeration would call the debug handler with a selector that does nothing |
| A second debug variant behind the duplicated ids | unknown | not traced |

A prepared experiment repoints two factory slots (for two settings pages) at the debug factory;
the changes are four bytes in total in one data table. Which on-screen page it affects was not
identified before the experiment, which is what flashing it was meant to reveal. **Result: not
yet recorded here.**

## Caution

Earlier modified images that changed tables consumed **at boot** hung the unit on its version
screen, and the cause was never settled (see the open question on boot-time checks in
[Open questions](../open-questions.md)). Tables read only when a page is entered are
believed safer, but that is an inference. Read [Safety and recovery](../../guides/safety-and-recovery.md)
before putting any change on a unit, and test the exact bytes in the [emulator](../../guides/emulator.md)
first.
