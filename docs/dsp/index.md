---
title: DSP
summary: The TR-8S voice DSP and the public, clean-room toolkit for writing voices for it — architecture, instruction set, the toolchain, a hands-on walkthrough, and what is left to build.
status: draft
nav_order: 4
has_children: true
---

# The voice DSP

The TR-8S makes its sound on a dedicated **voice DSP** — a small, free-running signal processor
separate from the ARM application CPU. This section is the front door to everything we know about it
and everything we have built on top of it: how the silicon is shaped, what its instructions compute,
the public host-side toolkit that turns a signal description into microcode for it, how to write a
voice with that toolkit, and the honest edge of what is done versus what is left.

Everything here is **clean-room and host-side**. The toolkit produces and simulates microcode; it
carries no firmware bytes, no key, and it does not flash a device. Getting a finished program onto a
physical unit is a separate, owner-run concern (see [safety model](../concepts/safety-model.md) and
[firmware image &amp; encryption](../concepts/firmware-image-and-encryption.md)).

## The pages

1. **[Architecture](architecture.md)** — what the DSP *is*: a statically-scheduled, free-running
   processor that runs a fixed packet of parallel operations every sample, its unit classes, register
   file and memory banks, and where its program lives.
2. **[Instruction set](instruction-set.md)** — the operation classes and what each computes, as the
   toolkit models them, and the measurement that pins them to silicon. Links to the
   [measured-behaviour evidence note](../analysis/internals/dsp-instruction-set.md).
3. **[The toolkit](toolkit.md)** — the `src/dsp` toolchain stage by stage (codec → IR → optimizer →
   scheduler → assembler → emulator → disassembler → authoring language), and the **seal** that keeps
   it honest.
4. **[Writing a voice](writing-a-voice.md)** — a worked, end-to-end walkthrough: a signal as Python,
   compiled to packets, rendered to a WAV. The fuller reference is [Authoring a
   voice](../guides/authoring-a-voice.md).
5. **[Roadmap &amp; status](roadmap.md)** — what is built and hardware-confirmed, what is deferred and
   why, and the project's standing ceiling.

## Where this came from

The instruction behaviour was recovered by **running known microcode on a real unit and reading the
results back** (see the evidence note). The toolkit is built only on what that measurement confirmed.
For the longer "why it is shaped this way" essay, see [DSP voice framework —
direction](../concepts/dsp-voice-framework.md).

## Prior work and credit

This toolkit is built on independent open reverse-engineering of the same BMC-DSP silicon, and reuses
one piece of it directly:

- **[RolandRevEng](../similar-projects.md)** (`oscairn`, MIT) — the **reference basis** for this
  package. The raw-word codec (`src/dsp/raw.py`) is **adopted from its `tools/bmc_dsp.py` and kept
  verbatim** apart from thin wrappers, under the MIT licence with the original copyright retained (see
  `src/dsp/NOTICE` and `REUSE.toml`). We also run it to verify instruction encodings.
- **[roland-plugout-reveng](../similar-projects.md)** (`enorrmann`, MIT) — the best public
  documentation of the BMC SoC and the DSP ISA, and the **slot-array packet layout** our
  [packing work](roadmap.md) follows (shipped and hardware-confirmed); several encodings were pinned by
  running its assembler as an oracle.

**What is ours:** everything else under `src/dsp` is clean-room code (GPL-3.0-or-later) — the
primitives, IR, optimizer, scheduler, assembler, emulator and front end are re-derived, and every
behaviour is pinned on hardware. Beyond the attributed `raw.py`, we vendor **no** other project's code,
and never any firmware bytes or keys. See [similar projects](../similar-projects.md) for each project's
licence and exactly how we use it.
