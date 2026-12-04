---
title: Safety model
summary: Three working rules that keep modification from bricking a unit — emulate before flash, one-command revert, and a freeze needs a timestamp.
status: draft
sources: [tr8s-team-update/docs/rules.md, tr8s-team-update/tasks/done/T18-emulator-harness.md, tr8s/analysis/code_layer.md, tr8s/analysis/boot_hang.md]
parent: Concepts
nav_order: 7
---

# Safety model

Modifying firmware on real hardware carries a real risk: a bad image can leave a unit
unresponsive ("bricked"). The project's safety model exists so that risk stays bounded and
recoverable. It rests on three rules, each learned the hard way.

## 1. Emulate before flash

Every change is run against the **final patched image bytes** in a function-level emulator
and must behave correctly there *before* it is ever written to hardware. The point is to
catch a mistake in software, where it costs nothing, rather than on a frozen unit, where it
costs a long recovery cycle. The emulator round-trips real data through the firmware's own
code, so "it worked in the emulator" is meaningful evidence, not a guess.

The counter-rule matters just as much: **no hardware until the static model predicts the
outcome.** Before asking for anything to run on the unit, state the observable result — what
appears on screen, what file is written, what the first bytes are — for *both* success and
failure. If the two outcomes would look the same, the experiment cannot teach you anything
and is not ready.

## 2. One-command revert

Always keep the original, unmodified update file staged. The TR-8S can be restored to stock
through the manufacturer's normal update path (entered independently of the running app), so
reverting is a single rehearsed step, not an improvisation invented in a panic. In practice
this has held up: the stock file reliably restores a unit even after a modified image failed
to boot. Keep your own firmware; keep a clean copy; never commit either to this repository.

## 3. A freeze needs a timestamp

The most expensive thing you can do is guess at a frozen unit. A failure must produce an
**observable signal** — a timestamp, an LED change, a byte written out, a file of a known
size — *before* it is allowed to become a hypothesis. Designing that signal in advance is
part of designing the change. This is the same discipline as rule 1 stated from the other
side: build the experiment so that success and failure are distinguishable from the outside.

## Why this is not over-caution

Attempts to boot modified images have so far not come up cleanly, and the reason is not yet
fully understood (it may involve a boot-time check the project has not located). That
uncertainty is precisely why the model is strict: when you cannot yet predict with certainty
that a change will boot, you lean on the emulator to gain confidence, on the rehearsed revert
to stay recoverable, and on observable signals so that every failure teaches you something.

## Supporting project habits

- **Evidence per claim.** Every finding carries its evidence (an address and what was read
  there, or a file offset and its bytes). "Probably" is written as "probably" and logged as
  an open question, not promoted to fact.
- **Record the correction.** When a new finding overturns an old note, the note is fixed in
  the same pass, because a stale note is worse than none — later work inherits it.
- **Two failures means re-test the premise.** If an approach fails twice, stop varying the
  implementation and re-derive the assumption underneath it.

## What we observed vs. what we infer

- **Observed.** The emulator round-trips real data through the firmware's own code; a
  no-change rebuild of an update is byte-identical to the original; the stock file restores a
  unit through the normal update path.
- **Inferred.** That an unlocated boot-time invariant may explain why modified images have
  not booted cleanly — hence the emphasis on predicting outcomes before touching hardware.

## Open unknowns

- Whether the unit enforces an image-level check at boot, and if so where, is unresolved.
  Until it is, running owner code on the device is treated as in-progress and gated behind
  the rules above.
