---
title: Authoring a voice
summary: A walkthrough of the public DSP toolchain — write a signal as a Python expression, add filter blocks, compile it (optimize + schedule) to microcode packets, and render it through the emulator to a WAV file. Host-side only; nothing here decrypts, re-encrypts or flashes.
status: draft
sources:
  - src/dsp/dsl.py
  - src/dsp/lib.py
  - src/dsp/compiler.py
  - src/dsp/optimize.py
  - src/dsp/voices/dsl_phasor.py
parent: Guides
nav_order: 8
---

# Authoring a voice

> The full reference for the **[DSP section](../dsp/index.md)**'s [writing a
> voice](../dsp/writing-a-voice.md) walkthrough.

This guide shows the public `src/dsp` toolchain end to end. For what each layer *is* and why it is
shaped this way, read [DSP voice framework](../concepts/dsp-voice-framework.md) first; this page is
the hands-on path. Everything runs offline on the host — it produces and simulates microcode and does
not touch a device.

The pipeline is: **author** a value graph → **compile** it (optimize, then schedule to packets) →
**emulate** it to samples → write a **WAV**.

## 1. Author with the expression front end

`dsl.Builder` lets you write the signal as ordinary Python arithmetic. `+ * -` and unary `-` build
IR nodes; plain Python numbers become constants.

```python
from dsl import Builder

b = Builder()
p = b.state(0.0)                       # a one-sample memory cell (z^-1)
inc = 2 * 440.0 / 96000                # a plain Python number
nxt = b.wrap(p + inc)                  # p + inc, wrapped into [-1, 1)
b.assign(p, nxt)                       # p takes nxt on the next tick
b.output(nxt)
```

Reading a state node gives its value from the previous tick; the assignment sets the next one. That
is the z^-1 every feedback filter is built from.

The fused multiply-accumulate ops (`macd`, `fmad`, `fmsd`, `sum3`, `cmac`) are **explicit** methods on
the builder — `b.macd(x, y, d)` is `x*y + d` with a single truncation, where `x * y + d` written with
operators truncates twice. The operators never silently fuse, so the arithmetic you write is the
arithmetic you get.

## 2. Compose filter blocks

`lib` provides reusable blocks. Each takes the builder and input node(s) and returns an output node,
so they chain by function call.

```python
import lib

b = Builder()
x = b.const(0.5)
y = lib.one_pole_lp(b, x, k=0.2)       # one-pole low-pass
y = lib.dc_block(b, y)                  # remove any DC offset
b.output(y)
```

Available blocks: `delay1` (one-sample delay), `one_pole_lp` / `one_pole_hp`, `dc_block`, `fir`
(direct-form FIR from a list of taps), and `biquad` (a two-pole, two-zero section). They are built
from the hardware-confirmed ops only, so they emulate exactly.

For the biquad, `design` turns a cutoff and Q into coefficients (standard bilinear-transform
sections): `design.lowpass`, `design.highpass`, `design.bandpass`, plus `design.is_stable`.

```python
import design

coeffs = design.lowpass(1200.0, 96000, q=0.707)   # cutoff 1.2 kHz at 96 kHz
y = lib.biquad(b, x, *coeffs)
```

## 3. Compile

`compiler.compile_graph` runs the optimizer (constant folding, common-subexpression elimination,
dead-code elimination) and then the scheduler/allocator, returning a `Program` of packets. It accepts
a `Builder` or a raw `Graph`. The optimizer is behaviour-preserving: the compiled program is bit-exact
to the unoptimized one, only smaller.

```python
from compiler import compile_graph, render

program = compile_graph(b)             # optimize + schedule
samples = render(b, 9600)              # compile, then emulate 9600 samples
```

## 4. Render to WAV

`render` returns the emulated samples; `write_wav` (in the phasor voice module) writes a mono
16-bit WAV at 96 kHz.

```python
from voices.phasor import write_wav

write_wav("voice.wav", render(b, 96000))   # one second at 96 kHz
```

## A complete example

`src/dsp/voices/dsl_phasor.py` is the hello-world phasor authored with the front end and compiled
front to back. It emulates bit-identically to the hand-built `voices/phasor.py`:

```python
from voices import dsl_phasor

samples = dsl_phasor.render(440.0, 96000)   # build -> compile -> emulate
```

`src/dsp/voices/filtered_saw.py` goes further — a sawtooth through a designed two-pole low-pass, the
classic subtractive voice — exercising the front end, a `lib` block, `design` and the compiler at once:

```python
from voices import filtered_saw

samples = filtered_saw.render(220.0, 1200.0, 96000)   # 220 Hz saw, 1.2 kHz low-pass
```

## Checking your work

Every module has tests next to it (`src/dsp/test_*.py`); run them with `python3 -m unittest` from
`src/dsp`. The key correctness property is the **seal**: an independent decoder reads the assembler's
own output and runs it through the emulator, so the packet encoding has behavioural ground truth. See
[Running the emulator](emulator.md) for the device-facing side, which is a separate, optional step —
the toolchain validates everything offline.
