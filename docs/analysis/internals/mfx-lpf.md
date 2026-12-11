---
title: MFX low-pass filter (measured)
summary: "An acoustic characterization of the TR-8S LPF multi-effect: filter order, how the Depth control maps to cutoff, and how the Resonance control maps to peak gain and Q. Measured on a running unit from its audio output, no firmware instrumentation."
status: draft
sources:
  - our own acoustic measurement of a running 3.0e unit (audio output captured to a host interface)
  - host-side spectral analysis (output PSD divided by a flat-filter reference)
parent: Internals
grand_parent: Analysis
nav_order: 24
---

# MFX low-pass filter (measured)

**Question.** The LPF multi-effect exposes a **Depth** knob and a **Resonance** knob over 0–255
each, plus a slope-type switch. What filter does that actually drive — how many poles, how does
Depth map to cutoff frequency, and how does Resonance map to the resonant peak? None of this is
printed on the unit; it comes out of the **audio output**. (observed)

Like the [delay interpolation](delay-interpolation.md) note, this is a clean-room acoustic
characterization: every number below is our own measurement of a running unit, not a firmware
read. It was a nice-to-have alongside the delay work — a way to look at the filter architecture
from the outside.

## Method

We route a broadband carrier (a drum voice) through the LPF multi-effect, capture the main output
to a host interface at the device's native **96 kHz**, and take a windowed power spectrum. Dividing
that spectrum by a **flat reference** — the same signal with the filter fully open (Depth 0) — gives
the filter's magnitude response directly, independent of the carrier's own spectrum. We then read
off the −3 dB cutoff, the asymptotic roll-off slope, and (for resonance) the height, frequency and
Q of the resonant peak.

A measurement caveat worth recording: a decaying percussive carrier has little *steady* energy below
~200 Hz, so once the cutoff drops that low the normalization band has to move down with it — a fixed
high passband band otherwise reads the reference itself rolling off and reports a false,
non-monotonic cutoff. (observed)

## Filter order

The asymptotic roll-off measured **−10 to −11 dB/oct** at every resolvable setting. That is a
**two-pole** filter (nominal −12 dB/oct; finite analysis windows and source-reference noise pull the
measured figure slightly under the ideal). It matches the effect's own "−12 dB" slope-type label.
(observed / inferred)

## Depth → cutoff

Depth is **inverse**: higher Depth = *lower* cutoff. With Resonance at 0:

| Depth | Cutoff (Hz) |
|------:|------------:|
|   0   | ~45 k (open) |
|  32   | ~2900 (soft knee) |
|  64   | 1920 |
|  96   | 1400 |
| 128   | 1010 |
| 160   |  700 |
| 192   |  400 |
| 224   |  190 |
| 240   |  150 |
| 255   |  150 |

Two things stand out:

- The map is **not log-linear** — the cutoff ratio per +32 Depth steepens from about 1.4× at low
  Depth to about 2.1× at high Depth. (observed)
- It **saturates near Depth 240**: Depth 240 and Depth 255 produce an identical response (cutoff
  ~150 Hz). The control reaches its minimum cutoff before the top of its numeric range. (observed)

## Resonance → peak gain and Q

With Depth fixed (pole near 1.5 kHz) and the output clipper switched **off** so the peak is not
clamped:

| Resonance | Peak gain (dB) |   Q |
|----------:|---------------:|----:|
|     0     |       0        |  —  |
|    64     |       0        |  —  |
|    80     |      0.2       |  —  |
|    96     |      1.9       |  —  |
|   112     |      4.7       | 1.3 |
|   128     |      8.1       | 2.3 |
|   160     |     16.3       | 6.2 |
|   192     |     26.1       | 20  |
|   224     |     36.5       | 51  |
|   255     |     46.3       | 86  |

- **Onset ~Resonance 85.** The bottom third of the control is flat — no resonant peak at all — then
  resonance engages. (observed)
- Above onset the peak gain is **roughly linear in dB**, about **0.3 dB per Resonance unit**.
  (observed)
- **Q grows super-linearly** (≈2 → 6 → 20 → 51 → 86), so the top of the range is effectively
  **self-oscillating** (a +46 dB, very narrow peak). (observed)
- The **resonant frequency tracks the Depth-set cutoff and is independent of Resonance** — raising
  Resonance sharpens and lifts the peak but does not move it. (observed)

## What this says about the architecture

A two-pole state-variable / biquad-style resonant low-pass with a dead zone at the bottom of the
Resonance control and a self-oscillating top is the textbook shape of a musical synth filter, so the
measurements are consistent with a standard resonant 2-pole design rather than anything unusual.
That the resonant frequency is set by Depth alone, with Resonance only controlling Q and peak height,
is the expected decoupling of cutoff and resonance in such a filter. (inferred)

The exact Depth→cutoff curve and the Resonance onset/saturation points are device-specific control
mappings, not a general filter property; they are reported here as measured, for anyone comparing an
emulation against the hardware. (observed)
