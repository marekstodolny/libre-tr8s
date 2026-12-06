---
title: Debug menu
summary: "The firmware contains a hidden debug page group that no user interface path ever selects; why it is unreachable, how the page registry works, and the four-byte data change that opened it on a real unit."
status: draft
sources:
  - our static analysis of the v3.00 application image (page registry and its consumers)
  - one on-device test of a four-byte data change (observed on a unit)
parent: Internals
grand_parent: Analysis
nav_order: 12
---

# Debug menu

The v3.00 image contains pages titled for a debug menu (items for a dump and a font view, and a
test file name). A normal unit never shows them. This page records why (static analysis) and the one change that
opened them on a real unit (see [the result](#result-it-worked-on-a-unit-observed)). Everything marked
hypothesis is still untested. See [Page system](page-system.md) for the surrounding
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

## The change that worked (observed)

The cheapest idea was tried first: point the page factory slots at the debug
factory. Two 32-bit words in the factory table were the whole change, four bytes of data and no
code:

| Slot | Was | Became |
|---|---|---|
| 0x60095604 | `0x6002E56B`: the normal factory for page 32 (id `0x070F`) | `0x6002F4C1` |
| 0x60095608 | `0x6002E7DB`: the normal factory for page 76 (id `0x1719`) | `0x6002F4C1` |

`0x6002F4C1` is the debug page factory (its class constructor is `0x6007CDC4`, its vtable
`0x600C192C`). Two normal pages were therefore repointed at it; one of them is the page reached
through UTILITY, then Version.

## Result: it worked on a unit (observed)

The change was flashed through the normal update path (the update file copied onto the unit's USB
volume, as in the [update procedure](../../guides/update-procedure.md)). It worked the first
time: opening UTILITY, then Version, showed the debug menu, with its dump and font items. Nothing
else changed.

Why it is the model for later work:

- **Data, not code.** No hook, no code cave, no trampoline: nothing the kernel's own object memory
  can overwrite (compare the [TCM module](tcm-module.md) note on the live tail of that region).
- **Read on demand, not at boot.** Those slots are read when a page is entered. Changes to tables
  consumed during boot are what hung earlier modified images.
- **Four bytes, fully checkable** in the image before flashing.

The lesson: prefer changing what the firmware already does, by pointing an existing mechanism at
different data, over inserting a new mechanism where there is no room. A later, larger step — a
minimal **code-cave insertion** on the live SysEx receive path — has since also run on a unit; its
hook site, reply route and dead-ends are written up in
[SysEx round-trip](sysex-live-roundtrip.md).

## Other ideas (hypotheses)

| Idea | Cost | Notes |
|---|---|---|
| Make the reset write index 93 instead of 0 | two bytes plus a small code cave | larger change; not needed now that the factory swap works |
| Re-target the page-open path | larger | the boot enumeration would call the debug handler with a selector that does nothing |
| A second debug variant behind the duplicated ids | unknown | not traced |

## Caution

Earlier modified images that changed tables consumed **at boot** hung the unit on its version
screen, and the cause was never settled (see the open question on boot-time checks in
[Open questions](../open-questions.md)). Tables read only when a page is entered
have now worked once (above), which is one observation, not a rule. Read [Safety and recovery](../../guides/safety-and-recovery.md)
before putting any change on a unit, and test the exact bytes in the [emulator](../../guides/emulator.md)
first.
