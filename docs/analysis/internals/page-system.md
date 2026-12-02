---
title: The page system and input dispatch
summary: How UI pages are registered in a flat descriptor table, lazily instantiated as objects, and reached by input — the encoder/button → event → page path through a message ring and jump table.
status: draft
sources:
  - clean-room analysis of the v3.00 application image (page registry, event pump, dispatch table)
  - clean-room analysis of the embedded UI layout text ("XITEM" widget descriptions)
parent: Internals
grand_parent: Analysis
nav_order: 9
---

# The page system and input dispatch

The TR-8S front panel is organised as a set of **pages** — the screens you move between with
the menu and mode buttons. This note describes how pages are registered, how one is turned
into a live object, and how a knob turn or a button press reaches that object's handler.
Addresses are from the v3.00 application image (base `0x60000000`); they are evidence for the
behaviour described, not reproduced code.

## The page registry

Pages are listed in a single flat table (near `0x6008D6D4`) of fixed 16-byte records, ending
in a terminator record whose id field is all-ones. There are on the order of a hundred live
entries. The table is indexed **directly by a small page index**, not searched by id.

Each record has this shape:

```
+0x00  u32   descriptor pointer   -> the page's static callback table
+0x04  u8    id_lo                page variant / sub-id
+0x05  u8    id_hi                page category / group
+0x06  u16   reserved             always 0
+0x08  u32   flags                display/capability bits, OR'd into the LCD control register
+0x0C  u32   constant             a fixed flag mask (7 on every live record)
```

The two id bytes are read individually as signed bytes; the "category" byte groups pages
(most ordinary pages share one category, with separate groups for system pages and the like).
The flags word is copied into the LCD controller when the page is entered. Navigation code
stores a page **index** into the registry, and the index — not the id — is what selects the
page.

## From descriptor to object

A registry entry's descriptor pointer is a **static table of callbacks**; the object that
actually draws and handles a page is created lazily the first time the page is entered.

The descriptor's first callback is the page's message handler. It is a small generic lifecycle
driver keyed on the message code carried in an 8-byte message:

- **enter** (code 1): allocate the page object, zero it, run its constructor, install the
  page's vtable (its class), store the object pointer in a fixed page slot, and forward the
  message on to it;
- **leave** (code 2): call the object's teardown method, run its destructor, and clear the
  slot;
- **any other code**: look up the current object in the slot and, if present, call its event
  method.

So "instantiate a page" is simply the descriptor's first handler running on the enter code;
the page's *class* is the vtable it installs, and the object's size is the allocation size
that handler requests. Different pages differ only in which descriptor pointer sits in their
registry record — the handler, vtable and size it names.

The current page index lives in a signed half-word inside the UI-state structure (near
`0x602578AA`). A dispatch helper takes an index (or the current one) and a message, checks it
against the active page, fetches that record's first callback, and calls it; a second variant
dispatches without the active-page guard.

## The input path: encoder/button → event → page

Input is decoupled from pages by a **message ring**. Controls post typed 8-byte messages; a
pump drains the ring and routes each message through a jump table to the current page.

The message is four 16-bit fields:

```
{ code, p0, p1, p2 }    # code selects the event kind; p0..p2 carry control id + value
```

The pieces are:

- a **256-slot ring** with separate read and write indices; a post enqueues at the write
  index (dropping if full), a pop dequeues (returning empty when drained);
- an **event pump** that loops, popping messages and dispatching each one;
- a **dispatch step** that, for codes below the table size (around 33 entries), uses a jump
  table to reach a small per-code wrapper. Each wrapper reads the message fields and forwards
  to the current page; if the page returns "not handled", a global default runs.

Each control posts its own event code. An encoder turn posts the encoder-turn code with the
encoder's index and the delta value; buttons and pads post their own codes with a control id
and value. The wrapper for the encoder events offers the value to the current page first and,
if the page does not consume it, routes it to the parameter engine object (see
[parameters](parameters.md)).

End to end, a knob turn travels:

```
encoder scan
  -> post encoder-turn event
  -> message ring
  -> event pump
  -> jump table (by event code)
  -> per-code wrapper
  -> dispatch to current page
  -> page record's first callback
  -> page object's event method
```

## Where screen layouts come from

The on-screen widgets themselves are described in **embedded text**, not binary tables. The
image contains a small vocabulary of macro-style tokens (an `XITEM_...` family — a plain
string box, parameter lists, and a character value box) followed by many comma-separated
instances. An instance names a column and row, the object it edits (a temporary buffer,
pattern-common data, an instrument, a kit control, system settings), the parameter id in
upper-snake-case (sources such as a backup source number, a kit or pattern copy/write/reload
number, a sample-import number, a category or tone selection), a value range, and an action
class that classifies the widget (standard, file, directory, program, reload, write, export,
exchange, value-only, and so on).

These instance strings are not parsed where they sit; a widget object is constructed and
**given a pointer to its layout text** in one of its fields, while the parameter reads and
writes go through a vtable interface (a getter, a setter, and a range query used to clamp the
value before writing, and only writing when the value actually changes). The practical
consequence is that the menu layout and its parameter bindings are readable, attributable
text attached to widgets by plain pointers.

## How you would add a page

From the structure above, adding a page means: append a 16-byte record to the registry before
the terminator (its array position becomes its index); point it at a descriptor whose first
callback allocates your object and installs your vtable on the enter code and forwards other
codes to the object's event method; and implement that vtable's teardown, destructor and event
method, the event method returning non-zero when it consumes an event. You navigate to the
page by setting the current-page index, which drives the leave/enter sequence for the old and
new pages.

## Known / inferred / unknown

- **Known.** The registry record format and index addressing; the lazy enter/leave/event
  lifecycle and the slot that holds the live object; the message ring, event pump, jump table
  and per-code wrappers; the encoder/button posting codes; the `XITEM` layout-text vocabulary
  and that the text is attached to widget objects by pointer.
- **Inferred.** The UI is built by a small in-string interpreter over the layout tokens
  (their consumer — the renderer/parser — was not located and likely lives in the same
  extension region as the rest of the dispatch).
- **Unknown.** The exact navigation routine that writes the current-page index and sequences
  leave/enter was located but not fully traced; the meaning of the per-page flag bits beyond
  "copied into the LCD controller" is not decoded.
