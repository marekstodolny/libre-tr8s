---
title: Writing a voice
summary: A short end-to-end walkthrough — author a signal as a Python expression, compile it to microcode packets, and render it to a WAV, all offline. Points to the full authoring reference for depth.
status: draft
parent: DSP
nav_order: 4
---

# Writing a voice

This is the short path from a signal idea to microcode you can hear. It runs entirely on the host — no
device, no keys. For the complete reference (every block, the coefficient designer, checking your
work), see [Authoring a voice](../guides/authoring-a-voice.md); for what each stage *is*, see [the
toolkit](toolkit.md).

Work from `src/dsp`. The whole loop is: **author** a value graph → **compile** (optimize + schedule to
packets) → **emulate** to samples → write a **WAV**.

## 1. Author the signal

`dsl.Builder` lets you write the signal as ordinary Python. `+ * -` build graph nodes; plain numbers
become constants. A `state` node is the one-sample memory (`z⁻¹`) every oscillator and filter is built
from — reading it gives the previous tick's value, assigning it sets the next.

```python
from dsl import Builder

b = Builder()
p = b.state(0.0)                 # one-sample memory cell
inc = 2 * 440.0 / 96000          # phase increment for 440 Hz at 96 kHz
nxt = b.wrap(p + inc)            # ramp, folded into [-1, 1)
b.assign(p, nxt)                 # p <- nxt next tick
b.output(nxt)
```

The fused multiply-accumulate forms (`b.macd`, `b.fmad`, `b.fmsd`, `b.sum3`, `b.cmac`) are **explicit**
methods — `*` then `+` never silently fuse, so the arithmetic you write is the arithmetic you get.

## 2. A wavetable oscillator

Runtime-indexed memory makes a table lookup a one-liner — a phase sweeps the table:

```python
b = Builder()
p = b.state(0.0)
w = b.wrap(p + (2 * 440.0 / 96000))   # phasor in [-1, 1)
b.assign(p, w)
phase01 = w * 0.5 + 0.5               # remap to [0, 1)
b.output(b.wavetable([-1.0, -0.5, 0.0, 0.5, 0.75, 0.9, 0.97, 0.99], phase01))
```

(Today a program reads **one** wavetable bank; the assembler rejects a second rather than miscompile —
see the [roadmap](roadmap.md).)

## 3. Compile and render

`compiler.compile_graph` runs the optimizer then the scheduler, returning a `Program` of packets;
`render` compiles and emulates in one call.

```python
from compiler import compile_graph, render

program = compile_graph(b)       # optimize + schedule to packets
samples = render(b, 96000)       # ... then emulate one second at 96 kHz
```

To write a WAV, use the helper in the phasor voice module:

```python
from voices.phasor import write_wav
write_wav("voice.wav", render(b, 96000))
```

## 4. Check it

Every module has tests beside it; run them with `python3 -m unittest` from `src/dsp`. The property that
matters is the [**seal**](toolkit.md#the-seal) — the assembler's output, decoded independently and
emulated, matches the direct emulation, so your compiled packets have behavioural ground truth.

## Worked examples in the tree

- `voices/dsl_phasor.py` — the hello-world phasor, authored with the front end.
- `voices/filtered_saw.py` — a sawtooth through a designed two-pole low-pass (the classic subtractive
  voice): front end + a `lib` block + `design` + the compiler at once.
- `voices/wavetable.py` — the wavetable oscillator above, end to end on the indexed-memory path.
