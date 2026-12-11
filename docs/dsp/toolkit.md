---
title: The toolkit
summary: The public src/dsp toolchain stage by stage — raw codec, primitives, dataflow IR, optimizer, scheduler and allocator, assembler with packet packing, bit-exact emulator, independent disassembler, and the authoring language — held together by the seal.
status: draft
parent: DSP
nav_order: 3
---

# The toolkit (`src/dsp`)

The toolkit is a host-side toolchain that takes a signal description and produces **DSP microcode**,
with an emulator to hear and check it offline. It is public, clean-room, and carries no keys or
firmware bytes. This page walks the pipeline stage by stage; for the hands-on path see [writing a
voice](writing-a-voice.md), and for the longer rationale see [DSP voice framework —
direction](../concepts/dsp-voice-framework.md).

The flow is one direction — a signal description in, microcode (and audio to check it) out:

```mermaid
flowchart LR
    codec["raw codec"] --> prim["primitives"] --> ir["dataflow IR"] --> opt["optimizer"]
    opt --> sched["scheduler +<br/>allocator"] --> asm["assembler<br/>(+ packet packing)"]
    asm --> words["microcode words"]
    asm --> emu["emulator"] --> samples["samples → WAV"]
    words --> dis["independent<br/>disassembler"]
    dis -. "the seal" .-> emu
```

## The stages

**Raw codec** (`raw.py`) — the DSP works in a non-IEEE 32-bit word format (sign, exponent selector,
magnitude). The codec converts to and from it exactly. Everything downstream carries **raw words as
integers**; a float appears only at the final `samples()` boundary, so there is no hidden rounding.
This one file is **adopted from RolandRevEng** (`tools/bmc_dsp.py`, MIT, kept verbatim apart from thin
wrappers — see [prior work and credit](index.md#prior-work-and-credit)); the rest of the pipeline is
our own clean-room code.

**Primitives** (`primitives.py`) — each hardware operation as a function over raw words, computed in
exact integer arithmetic and truncated the way the silicon was measured to truncate. This is where the
[instruction set](instruction-set.md) becomes executable: `add`, `mul`, the fused `macd`/`fmad`/`fmsd`,
`sum3`, `cmac`, `min`/`max`/`abs`, `wrap`/`tri`/`clamp`, `select`, the Newton step, and the
indexed-memory ops.

**Dataflow IR** (`ir.py`) — a typed value graph: nodes are primitives (or constants, state cells, a
wavetable read), edges are values. It is chip-shaped but language-agnostic — the asset every front end
lowers into. No arithmetic happens here; it is structure only.

**Optimizer** (`optimize.py`) — a behaviour-preserving sweep before lowering: **constant folding**
(evaluated with the primitives' own exact semantics, and applied only when the folded word re-encodes
exactly, so the seal stays bit-exact), **common-subexpression elimination**, and **dead-code
elimination**. The compiled program is bit-identical to the unoptimized one, only smaller.

**Scheduler and allocator** (`schedule.py`) — the core engineering. It orders the graph into packets,
assigns the 8 registers and the memory cells, and honours the processor's timing and memory rules. Two
hardware-measured facts shape it:

- **Feedback state cells live on their own memory port**, separate from the output port — a value
  written to output is never read back by the state read, so the generated code keeps them apart.
- That state port **forwards within a tick** (a value stored is readable later the same tick), which is
  exactly what a spill slot needs — so when a graph has more live values than registers, the allocator
  **spills** the least-soon-needed one to a scratch state cell and reloads it. Voices are no longer
  bounded by the register count.

**Assembler** (`asm.py`) — lowers packets to microcode words, padding to the install window. It also
does **look-ahead packet packing**, fusing independent ops into one packet to raise density without
changing results. Several packet shapes are supported:

- **AA / AB** — two independent arithmetic ops, or an arithmetic op plus a min/max op, both slot-free
  with register operands.
- **AT** — an arithmetic op beside a memory transfer that names its data address through a
  **slot-array reference** (the general multi-unit packet layout, where transfers and immediate
  operands share one slot array).
- **Immediate overlay** — a constant folded into a co-packed arithmetic op's immediate field, read
  from a bitstream laid over the slot array.

AA, AB, AT, immediate packing **and the two-transfer TTRR shape** are all **hardware-confirmed** to
commit in parallel on the unit, and are on when packing is requested. TTRR packs two slot-reference
transfers (two independent stores, two loads, or a store beside a load) into one packet; measured on the
unit, both transfers commit their own value to their own cell. An earlier campaign *appeared* to show the
two transfers collapsing onto one value — that was a **probe bug**, not silicon: the probe wrote cells
through one data port but read them back through a different one (the readback could only observe writes
on its own port), so it never saw the stored cells. Pairing the ports resolved it, and reading the exact
store form the packer emits (the same form the prior-art firmware uses for stereo output) returned both
distinct values. Packing is opt-in overall and changes **density only, never results** — guarded by the
register-independence and alias-safety tests that the seal cannot check for it. (`allow_ttrr=False` can
still force two single packets.)

**Emulator** (`emu.py`) — runs a scheduled program offline, tick by tick, over raw words. It is the
behavioural ground truth: a voice can be heard and checked with no hardware. Registers, feedback
cells, hidden index registers and memory banks are all modelled.

**Disassembler** (`disasm.py`) — an **independent** decoder of the microcode words, sharing no code
with the assembler. It exists for the seal.

**Authoring language** (`dsl.py`) — a Python-expression front door: `+ * -` build IR nodes, scalars
lift to constants, and the fused multiply-accumulate forms stay explicit (they truncate once where `*`
then `+` truncate twice). Deliberately swappable — other front ends can lower into the same IR.

## The seal

The toolkit's central correctness property:

> `run_words(assemble(program)) == Emulator(program)` — bit-for-bit.

The assembler emits words; the **independent** disassembler reads them back into ops; the emulator runs
those. If that matches running the original program through the emulator directly, the packet encoding
has behavioural ground truth — a bug in either the assembler or the decoder breaks the equality. A
property-based fuzz test exercises the seal across randomized programs, including packed packets and
the indexed-memory path. The one thing the seal **cannot** catch is a wrongly-packed *dependent* pair
(both sides run sequentially), so packet independence is guarded separately with hardware reasoning.

## What is built

- The **single-operation arithmetic set**, hardware-confirmed bit-for-bit.
- The **multi-operation operations** the chip delivers only inside packets — conditional select, the
  coefficient multiply-accumulate, the Newton reciprocal step — plus **AA / AB / AT / immediate**
  packing (hardware-confirmed) and the **slot-array encoder** that packs transfers and immediates into
  one multi-unit packet (two-transfer TTRR hardware-confirmed on the unit and enabled, alongside AT and
  immediate overlay).
- **Register spilling** to state-cell scratch slots.
- A **block library** (`lib.py`): one-pole low/high-pass, DC blocker, FIR, biquad, one-sample delay —
  built only from confirmed ops, so they emulate exactly — with **biquad coefficient design**
  (`design.py`).
- **Runtime-indexed memory**: `wavetable(table, phase)` and a wavetable-oscillator voice, sealed
  bit-exact and hardware-confirmed (see [architecture](architecture.md) and [roadmap](roadmap.md)).
- **Worked voices** (`voices/`): a phasor, a 440 Hz sine, a filtered saw, and the wavetable oscillator,
  rendered to 96 kHz WAV.

For what is deferred and why, see the [roadmap](roadmap.md). For the device-facing side — running a
finished program on a real unit — see [running the emulator](../guides/emulator.md); that is a
separate, optional, owner-run step, and the toolchain validates everything offline without it.
