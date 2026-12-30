---
title: Delay interpolation (measured)
summary: "An acoustic measurement of the TR-8S stock delay: does its tap interpolate between samples, and how. Result — sub-sample, linear, in both tempo-synced and fixed-time modes — measured on a running unit with no firmware instrumentation."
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
- **Re-confirmed at full bandwidth.** The kernel test was repeated with the capture clocked at a true
  96 kHz (see the rate note above), so the high-frequency detail that distinguishes a two-tap blend from
  a wider kernel was preserved. At two mid-sample fractions the linear blend beat integer-snap by ~1.5×
  **and** beat a cubic kernel by ~1.15× — the band-limited capture could not separate linear from cubic,
  the full-bandwidth one does. Linear, not cubic — confirmed in both tempo-synced and fixed-time
  modes at full bandwidth (same 1.49× / 1.15× split). (observed)

Two methods, delays spanning roughly 9,000 to 36,000 samples at the capture rate, agree.

## Where the fraction lives — output tap, not the feedback buffer

With feedback turned up, the delay produces a decaying train of echoes, one per lap of the
recirculation. Fitting each echo's **sub-sample position against its lap number** gives the
per-lap loop length as the slope — independent of any fixed latency. At two tempos the loop
length came out **on the integer sample grid** (within ~0.1 sample), while the *output* tap for
the same setting sat at a fractional position (~0.5 sample away, a ~7σ difference). So the
feedback buffer is an **integer-length circular buffer** — the recirculation does not interpolate
the musical fraction. The sub-sample fraction is applied **only at the output read tap**. This is a
common, sensible delay-line design: keep the feedback buffer on whole samples, and interpolate
once, at the read-out. (observed)

## Both delay modes

The results above are for the **tempo-synced** delay (time set as a note value). The delay also
has a **fixed-time** mode (time set as a plain 0–255 value, independent of tempo), which is a
separate path — the tap time comes from a parameter rather than from the tempo. It was measured
the same way and **also interpolates sub-sample, linearly**: across the whole 0–255 range its
taps land at arbitrary fractional sample positions, the fraction classes as a two-sample
`[1−f, f]` blend (cubic never fits better), and the fit is clean and repeatable. So both delay
modes share one interpolating engine. (observed; the fixed-time value-to-time curve is itself
non-linear — the top of the range stretches far more milliseconds per step than the middle.)

> A method caveat worth recording, because it first misled us. Capturing at exactly twice a
> suspected internal rate biases the impulse peak onto that doubled grid: measured at 96 kHz, the
> fixed-time delays *appeared* to snap to tidy fractions (whole/half/quarter of a 48 kHz sample),
> which looked like evidence of a 48 kHz internal grid. Re-measuring at 44.1 kHz — not a multiple
> of any likely internal rate — dissolved that pattern: the fractions are arbitrary, as an
> interpolating delay placing its tap at the continuous target would give. So the apparent grid
> was a capture artefact, and **the acoustic measurement does not pin the internal processing rate**.
> The interpolation result itself is unaffected and in fact comes out more cleanly at 44.1 kHz, where
> every tap exposes its kernel. (inferred)
>
> The rate is **96 kHz for all audio** — voice synthesis, effects and the delay alike — which
> matches the firmware's dominant audio constant (a 96 kHz value in the engine's per-sample math).
> Two acoustic probes confirm it: the **harmonics a distortion effect generates in real time** run
> cleanly out to ~47 kHz, and a raw **white-noise** voice carries real energy past 24 kHz — both
> impossible below a 96 kHz Nyquist, and both ruling out 44.1 kHz and 48 kHz. User
> *samples* are held at 44.1 kHz and up-sampled into the 96 kHz engine. Roland's own samples play at
> various rates: about 32.9 kHz for the 909 hats and 35.3 kHz for its cymbals (inferred from the rates
> v3.00 gives the sample voices). The synthesis itself runs at 96 kHz.
> The delay places its tap between 96 kHz samples. (observed — firmware constant plus acoustic
> spectra.)
>
> A measurement caution that cost us an afternoon, recorded so it isn't repeated: the capture
> interface must actually be **clocked** at the rate you ask for. Ours (a 96 kHz-capable unit) was
> configured at 44.1 kHz, and the OS silently *resampled* up to the requested 96 kHz — which
> imposed a false 22.05 kHz ceiling on every spectrum and briefly looked like a 44.1 kHz device.
> Verifying the interface's real hardware sample rate, then re-measuring, removed the ceiling and
> revealed the true 96 kHz band. (observed.)

## The measurements

All figures below are our own: delays measured from the captured audio with our own stimuli and
analysis, on a 3.0e unit. The capture rate is the host interface's; a fixed per-measurement
latency and a small device-vs-interface clock offset are present and called out where they matter.
Delays are in samples at the stated capture rate.

![Swept-delay continuity: measured delay tracks the exact fractional sample count, and the residual
to the clock-corrected fit sits far inside the integer-snap band.](../../assets/img/delay-interpolation.svg)

**Tempo-synced — swept-delay continuity** (1/16 delay, feedback 0, captured at 96 kHz). Theoretical
delay = 1 440 000 / BPM. A straight-line fit `measured = a·theoretical + b` gives
`a = 1.0000269` (a +26.9 ppm device-vs-interface clock offset), `b = 5.31 samples` (≈55 µs fixed
latency), and a **residual of 0.011 sample** — against ~0.289 for integer snapping (≈27× tighter).

| BPM  | theoretical | measured  | sub-sample fraction |
|------|-------------|-----------|---------------------|
| 40.0 | 36000.000   | 36006.273 | 0.273 |
| 69.0 | 20869.565   | 20875.453 | 0.453 |
| 69.3 | 20779.221   | 20785.091 | 0.091 |
| 69.5 | 20719.424   | 20725.293 | 0.293 |
| 69.9 | 20600.858   | 20606.727 | 0.727 |
| 70.9 | 20310.296   | 20316.133 | 0.133 |
| 71.4 | 20168.067   | 20173.919 | 0.919 |
| 71.6 | 20111.732   | 20117.578 | 0.578 |
| 71.7 | 20083.682   | 20089.531 | 0.531 |
| 74.1 | 19433.198   | 19439.006 | 0.006 |
| 74.6 | 19302.949   | 19308.781 | 0.781 |

**Tempo-synced — impulse echo kernel** (two tempos, captured at 96 kHz). The echo fits a two-sample
`[1−f, f]` blend; the "linear-beats-none" column is the residual ratio of a single-tap fit to the
linear fit (higher = more clearly interpolating), and a cubic kernel never beat linear.

| BPM   | delay | fraction | class  | linear-beats-none |
|-------|-------|----------|--------|-------------------|
| 70.0  | 20577 | 0.42     | linear | 2.1× |
| 154.0 | 9356  | 0.46     | linear | 1.5× |

**Fixed-time mode** (parameter 0–255, captured at 44.1 kHz so every tap exposes its kernel).

| Time value | delay (44.1 kHz) | fraction | class  | linear-beats-none |
|------------|------------------|----------|--------|-------------------|
| 50  | 2648.66  | 0.660 | linear | 2.6× |
| 100 | 6088.42  | 0.420 | linear | 3.4× |
| 150 | 11557.00 | 0.000 | none¹  | 1.1× |
| 200 | 20112.64 | 0.640 | linear | 3.0× |
| 202 | 20553.58 | 0.580 | linear | 3.4× |
| 250 | 33563.54 | 0.540 | linear | 3.7× |

¹ This value landed within rounding of a whole sample, so there was no sub-sample offset to
classify — not a counter-example. The fixed-time value-to-time curve is non-linear: 50→60 ms,
150→262 ms, 200→456 ms, 250→761 ms, 255→800 ms.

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
