---
title: Delay interpolation (measured)
summary: "An acoustic measurement of the TR-8S stock delay: does its tap interpolate between samples, and how. Result — sub-sample, linear, in both tempo-synced and fixed-time modes — measured on a running unit with no firmware instrumentation; the measurement also pins the internal rate at 48 kHz."
status: draft
sources:
  - our own acoustic measurement of a running 3.0e unit (audio output captured to a host interface)
  - two independent host-side analyses of that audio (impulse-response and swept-delay)
parent: Internals
grand_parent: Analysis
nav_order: 23
---

# Delay interpolation (measured)

**Question.** When the stock delay's time lands *between* two samples — which a tempo-synced delay
almost always does — does the tap **interpolate** (read a weighted blend of neighbouring samples) or
**snap** to the nearest whole sample? And if it interpolates, with what rule?

This is the one delay behaviour that memory inspection cannot answer: the tap only does its work
inside the running audio pipeline, so a static or peek-based differential sees nothing. The answer has
to come from the **audio output**. (observed)

## Method

We drive the delay with our **own** generated stimuli (so the input is known exactly), play them
through the stock delay, capture the device's main output to a host audio interface, and analyse the
recording. Two independent stimuli, two independent maths — a cross-check, not a single number:

- **Impulse.** A single-sample click. Through a fractional delay its echo *is* the interpolator's
  impulse response. Classifying the echo's shape says whether the tap is a single integer sample
  (no interpolation), a two-sample blend (linear), or a wider kernel (cubic/sinc). It also reads the
  fraction directly from the two-sample split. The capture path (converters, AC-coupling) is divided
  out by using the *direct* hit as the template.
- **Log sine sweep.** Matched-filtering the capture against the known sweep collapses each arrival to
  a sharp peak; the echo peak's **sub-sample position** is the delay to a fraction of a sample. Sweeping
  the tempo moves the delay across many sample boundaries, so a run of captures maps the delay the device
  actually produces against the delay the tempo *asks* for.

Hits were MIDI-triggered one at a time with the sequencer stopped, so each capture is a clean
direct-plus-echo. (observed)

## Result — sub-sample, linear

**The tap interpolates between samples, and the interpolation is linear.**

- **Swept-delay continuity** (eleven tempos spanning a ~1.9× delay range, sub-sample fractions spread
  evenly across 0→1): the measured delay rode the tempo-derived sample count as a straight line with a
  **residual of about 0.01 sample**. Integer-sample snapping would instead scatter the residual by about
  0.29 sample (the spread of rounding to the nearest whole sample); the measurement is roughly **27×
  tighter** than that. The tap sits at the exact fractional sample — integer quantisation is excluded.
  (observed)
  - The straight-line fit also showed a small constant slope — a ~27 ppm offset between the device's
    clock and the capture interface's clock, i.e. two independent crystals — plus a fixed ~55 µs
    latency. Both are expected artefacts of measuring one clock against another and do not bear on the
    interpolation question. (inferred)
- **Impulse echo shape** (two different delays): the echo was a **two-sample `[1−f, f]` blend**, not a
  single integer tap and not a wider (cubic) kernel, with the recovered fraction matching the swept
  measurement's prediction at each delay. (observed)

Two methods, delays spanning roughly 9,000 to 36,000 samples at the capture rate, agree.

## Both delay modes, and a 48 kHz grid

The results above are for the **tempo-synced** delay (time set as a note value). The delay also
has a **fixed-time** mode (time set as a plain 0–255 value, independent of tempo), which is a
separate path — the tap time comes from a parameter rather than from the tempo. It was measured
the same way and **also interpolates sub-sample, linearly**: its taps land *between* whole
samples (not only on them), and where the echo kernel is readable it is the same two-sample
`[1−f, f]` blend. So both delay modes share one interpolating engine. (observed)

Measuring the fixed-time delays also pins the **internal processing rate at 48 kHz**: the
longest fixed time is 800.0 ms, which is an exact whole number of samples at 48 k, and every
fixed-time delay measured lands on a whole, half, or quarter of a 48 k sample. The delay runs on
a 48 kHz grid and positions its tap at fractional 48 k samples. (observed; the fixed-time
value-to-time curve is non-linear — the top of the range stretches far more milliseconds per
step than the middle.) (observed)

> One caveat on method: capturing at 96 kHz — exactly twice the 48 kHz internal rate — hides the
> echo *shape* whenever a tap lands on a whole or half 48 k sample (those fall on whole 96 k
> samples), so only some fixed-time points expose the kernel. Capturing at a rate that is not a
> multiple of 48 kHz removes that blind spot. The *presence* of interpolation is unaffected — it
> shows directly in the taps that land between samples. (inferred)

## Why it matters

The project's composable fractional delay (`delay_mod_frac`, see the
[DSP roadmap](../../dsp/roadmap.md)) builds sub-sample delay as exactly this `[1−f, f]` linear blend
from already-sealed operations. That block was written to a model inferred from same-silicon material;
this measurement **confirms the model on the real device** rather than assuming it. The native delay-tap
opcode itself is still left unencoded — it no-ops outside the live pipeline, so there is nothing to seal
against — but its *behaviour* is no longer an open question. See the
[DSP instruction set](../../dsp/instruction-set.md) for where the native tap sits relative to the
composable family, and [open questions](../open-questions.md) for the status of the broader delay work.

> The captured audio, the stimulus files, and the analysis tooling are kept off the public tree (they
> are sound samples and bench scratch); this note records only *what was learned*.
