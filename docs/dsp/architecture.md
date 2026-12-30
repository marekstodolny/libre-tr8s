---
title: Architecture
summary: How the TR-8S voice DSP is shaped — a free-running, statically-scheduled processor that runs one fixed packet of parallel operations every sample, with a small register file, feedback state cells, and runtime-indexed memory banks.
status: draft
parent: DSP
nav_order: 1
---

# DSP architecture

The TR-8S's voice engine runs on a **BMC-family DSP** — the same lineage of Roland signal processor
documented by independent work on the SYSTEM-1/8 and Fantom-0 (see [similar
projects](../similar-projects.md)). This page describes how that processor is shaped, at the level the
toolkit needs to generate correct code for it. All of it is observed behaviour; the exact per-opcode
encodings live in the toolkit's source ([`src/dsp/asm.py`](toolkit.md)), not tabulated here.

## A free-running, statically-scheduled processor

The DSP is **not** a program-counter machine that branches and loops. It runs a **fixed program** that
repeats once per audio sample, forever, at a timing constant the firmware fixes to **96 kHz**. "A
voice" is just what that program computes from its inputs and its own feedback memory.

There is one kind of control flow. The main programs in v3.00 **call sections as subroutines, or
skip them**, depending on flags 24–31, which the firmware sets through the low byte of the per-DSP
register `+0x318`. No loops were seen: each instruction ran at most once a sample. This comes from
tracing DSP0 and DSP1 of v3.00 in an emulator, and has not been measured on a unit. The toolkit
doesn't use it: its programs run top to bottom.

The fixed, once-per-sample program is the single most important fact about the target. It means the hard part of authoring is not
syntax but **scheduling** — laying a signal graph out across a fixed, parallel instruction format so it
computes the right thing within one sample's budget. The [toolkit](toolkit.md) is built around that.

## Packets and parallel units

The program is a sequence of **packets**. One packet can drive **several execution units at once**, in
parallel. The units fall into a handful of classes (detailed on the [instruction
set](instruction-set.md) page):

- **A — arithmetic**: add, reverse-subtract, multiply, the fused multiply-add family, a three-input
  sum, a register move, and a Newton-Raphson reciprocal step.
- **B — compare / shape**: minimum, maximum, absolute value, and the range-shaping operations
  (saturate, wrap, triangle fold) that build oscillators and envelopes.
- **M — multiply-accumulate**: the core synthesis operation, with a gated product and a coefficient
  path.
- **C — conditional**: run or suppress another unit in the same packet based on a latched flag — the
  engine's branch-free way of making a decision.
- **T — transfer**: move values between registers and memory banks.

### Parallel commit (measured on hardware)

When a packet fires several ops at once, they **all read the register file as it was before the
packet**, and their writes land afterward — there is no forwarding of one op's result to another op in
the same packet. Confirmed on a real unit: in a two-op packet the second op read the *old* value of a
register the first op was writing. The practical consequence the toolkit lives by: two ops may share a
packet only if they are **register-independent** (no op reads or overwrites another's register). This
independence is the one correctness rule that the toolkit's offline seal cannot catch for it, so it is
guarded explicitly in the scheduler.

## The register file and hidden index registers

- **8 data registers** (r0–r7) hold working values. Store and some other forms address them as `8+r`.
- **4 hidden index registers** (h4–h7) hold *addresses/phases* for memory access, set by a dedicated
  op. The important one, **h6**, is a fractional phase in [0, 1): a memory read scaled by it (`floor(h6
  · 16384) + Y`) is exactly a **wavetable / table lookup**.

## Memory: feedback state, output, and indexed banks

The DSP touches memory through distinct **ports and banks**, and keeping them straight is load-bearing
for correct code:

- **Feedback state cells** — the `z⁻¹` memory every filter needs. A value written here is read back on
  the *same* port later; this is where a voice's recursion and the scheduler's register spills live.
- **The output port** — where a program's host-readable result is written. Measured fact: a value
  written to the output port is **not** read back by the state read — the two ports are separate, so
  the toolkit never crosses them.
- **Indexed banks** — runtime-addressed memory. A write/read pair (`stidx`/`ldidx`) lands at `bank[floor(h6
  · 16384) + Y]`, which is what makes **wavetable lookup** and **modulated delay** (both shipped)
  possible. This was sealed on a real unit: a value written at one index reads back at that index, and
  two values at two indices each read back their own, so the address genuinely tracks the phase
  register rather than aliasing one cell.
- **Read views** — the same bank memory is also exposed through float-converted and saturated
  projections of the raw words; the toolkit works in the raw representation end to end (see the
  [codec](toolkit.md)).

## Multiple instances, and where the program lives

The chip provides **several DSP instances** (a master and slaves), each with its own program and memory
window, so the engine can spread voices across them. The operational program is **staged from the
firmware image into the DSP's program RAM at boot** — it is not a separate external flash blob; a
descriptor table copies each instance's program into place and verifies it. That same documented
load route is what the measurement rig reuses to install a known program, run one tick, and read the
result back. (See [open questions](../analysis/open-questions.md) for the load-route and
operational-program findings, and the [memory map](../concepts/memory-map.md) for the address regions.)

## Why this shape matters for authoring

Because a toolkit program is fixed and free-running, a voice is a **dataflow graph** compiled into **packed
parallel packets** with explicit register and memory allocation — there is no stack, no calls, no
loops to lean on. The [toolkit](toolkit.md) exists to do exactly that lowering, and to let you *hear*
the result offline before it ever reaches hardware.
