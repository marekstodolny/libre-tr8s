---
title: Safety and recovery
summary: A how-to for not bricking your own unit — keep a pristine copy of your update file, know the manufacturer's recovery path, emulate before you flash, make every failure observable, and bring your own firmware.
status: draft
sources:
  - the project's working rules
  - the explanatory safety model and boot notes
parent: Guides
nav_order: 1
---

# Safety and recovery

This is the practical checklist that keeps experimentation on your own TR-8S recoverable. It
turns the reasoning in the [safety model](../concepts/safety-model.md) and the
[boot notes](../concepts/boot.md) into things to actually do. The principle underneath all of
it: a modified image that will not boot leaves a unit unresponsive ("bricked"), and the only
cheap failure is one you can undo and one you can see.

> This project ships no firmware, no samples and no manufacturer code. Everything below uses
> **your own** update file and the manufacturer's **own** update mechanism. Bring your own
> firmware.

## 1. Keep a pristine copy of your own update file

Before you touch anything, take the original, unmodified update file you downloaded for your
unit and put a known-good copy somewhere safe and separate from your working area. This copy
is your return ticket. Treat it as read-only: never overwrite it, and never let a build tool
write into the same folder.

Do **not** commit that file (or any firmware, sample, or key material) into this repository or
any public repository — it stays on your own machine. The project's publishing policy and the
pre-commit guard exist to stop exactly that.

## 2. Know the recovery-to-stock path before you need it

The TR-8S can be restored to stock through the manufacturer's **normal update path**, which is
entered independently of the running application (by holding the panel's shift control while
powering on, then supplying the update file). Because that path does not depend on the running
app, it still works after a modified image has failed to start. In practice the pristine stock
file reliably brings a unit back this way.

Rehearse it once with your stock file *before* you ever flash a modification, so that recovery
is a single step you have already done, not an improvisation invented during a panic. Keeping
a current backup of your own kits, patterns and settings on an SD card first is part of the
same habit.

**Where the risk actually is.** Applying the manufacturer's **own, unmodified** update file
through this update path is the ordinary, supported operation Roland ships for every owner; it
carries no added risk here and is exactly what the step above has you rehearse. The risk comes
only from supplying some **other** image — anything you have altered — because a change that will
not boot leaves the unit unresponsive. That case is the recoverable one: the same stock update
path, which does not depend on the running application, brings the unit back. So the rule is
simply: a modified image is the risky input, and a pristine stock update is the undo.

## 3. Emulate before you flash

Run every change against the **final patched image bytes** in a function-level emulator and
confirm it behaves correctly there *before* writing anything to hardware. The point is to
catch a mistake where it costs nothing instead of on a frozen unit. Because the emulator
round-trips real data through the firmware's own code, "it worked in the emulator" is
meaningful evidence, not a hope.

See [Running the emulator](emulator.md) for how to set it up with your own image.

The counter-rule is just as important: **no hardware until the static model predicts the
outcome.** Before you ask anything to run on the unit, write down the observable result — what
appears on screen, what file is written, what the first bytes of that file are — for *both*
success and failure. If the two would look identical, the test cannot teach you anything and
is not ready.

## 4. A freeze needs a timestamp

The most expensive thing you can do is stare at a frozen unit and guess. Design every
experiment so that a failure produces an **observable signal** — a timestamp, an indicator
change, a byte written out, a file of a known size — *before* it is allowed to become a
hypothesis. Building that distinguishing signal is part of building the change, and it is the
same discipline as rule 3 seen from the other side: make success and failure tell themselves
apart from the outside.

A couple of supporting habits make recovery smoother in practice:

- **If something fails twice, re-test the premise.** Stop varying the implementation and
  re-derive the assumption underneath it; write down what would have to be true for the
  approach to work.
- **Record the correction.** When a new finding overturns an earlier note, fix the note in the
  same pass — a stale note is worse than none, because later work inherits it.

## Why the caution is warranted

Attempts to boot modified images have so far not come up cleanly, and the reason is not yet
fully understood — it may involve a boot-time check the project has not located (see the
[boot notes](../concepts/boot.md)). That uncertainty is exactly why the discipline is strict:
when you cannot yet predict with confidence that a change will boot, you lean on the emulator
for confidence, on the rehearsed restore for recoverability, and on observable signals so that
every failure teaches you something. None of this is over-caution; it is what keeps a cheap
mistake from becoming a long one.
