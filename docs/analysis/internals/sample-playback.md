---
title: Sample playback — PCMT record to audio, and the DSP boundary
summary: The ARM core loads PCM, programs voice descriptors, and services DMA/IRQs; the per-sample synthesis (loop, pitch, gain, mix) runs on the BMC DSP co-processor and is off-image.
status: draft
sources:
  - tr8s-team-update/tasks/done/T13-sample-playback-path.md
  - tr8s-team-update/tasks/done/T12-parameter-consumption.md
  - tr8s/analysis/dsp_programs.md
  - tr8s/analysis/main_cpu_io.md
parent: Internals
grand_parent: Analysis
nav_order: 7
---

# Sample playback: from a PCMT record to the DAC

This note traces a tone-sample from its bank record to audio output, and states clearly where
the ARM core's job ends and the DSP co-processor's begins. Addresses (v3.00 ARM image, base
`0x60000000`) are evidence only.

## The headline: per-sample synthesis is off-image

On the TR-8S the actual per-sample playback — voice fetch, pitch/interpolation, loop-point
compare, and the gain multiply/mix — is **not performed by the ARM core and is not in this
image**. It is offloaded to a **BMC DSP co-processor** reached through a register/mailbox block
(near `0x41100000`), driven by a DSP driver module (its presence proven by 120+ embedded
`__FILE__` assert strings naming the BMC DSP driver source). [observed, T13] The ARM's role is:
load PCM into wave memory, program the DSP's voice descriptors, and service DSP completion
interrupts. So the trigger-to-DAC chain is traceable up to the DSP boundary; everything past it
runs in DSP firmware that is statically invisible here. [observed, T13]

## The PCMT record (voice parameters)

A pcm-tone record is `0x40` bytes. Its fields are wave-memory pointers and counts filled at
load time (they are zero in ROM presets): address(es), size, start, end, end-max, sampling
(pitch), channel, and gain. In an exported file these hold the concrete start/end/plane/loop
addresses; in a preset they are zero and derived at load. [observed, T13; reconciled with T17]
These fields are the voice parameters the ARM hands to the DSP.

## The hardware blocks (observed)

- **BMC DSP interface (near `0x41100000`)** — a mailbox/status peripheral. A completion ISR
  dispatcher reads per-channel status words, clears them, stores the value into a RAM struct,
  bumps a counter, and calls a per-channel callback. Channel configuration is read through a
  channel-to-register-block pointer table; seven channels are indexed. [observed, T13]
- **Chained DMA (CPDMAC)** in the same block. A debug formatter prints the transfer-descriptor
  fields verbatim, so a descriptor is `{Source, Dest, Count, Curr, Next}` — a scatter/gather
  linked list. The concrete values are runtime RAM, not ROM constants, so they are not
  statically determinable. [observed, T13]
- **Audio codec / serial-audio bring-up** — a routine polls a ready bit, programs clock-generator
  dividers, and enables the audio clock; the audio IRQ is enabled through an NVIC helper.
  [observed, T13]
- **Analog output path** — debug strings name DAC/amp init and mute controls and a "Check CORE0
  Exists" check, confirming a multi-core DSP plus a muteable amp, all programmed by the ARM.
  [observed, T13]

## The trigger path (as far as visible)

A sequencer step / note-on resolves a tone id (via the kit → instrument block) to a PCMT record,
and the DSP driver copies the record's `{Address, Start, End, EndMax, Sampling, Gain}` into a
DSP voice slot through the `0x41100000` block; the DSP then plays the voice. [observed/inferred,
T13] The ARM audio engine does **not** read the PCMT bank for playback — every located reference
to the pcm-tone bank base is registry/section-table/serializer code, none is a sample reader.
[observed, T13] This corroborates the parameters note (no per-parameter DSP apply is reachable
from the kit anchors). Large samples are streamed into DSP wave RAM on demand against a prefetch
threshold, not all held resident (debug strings reference a wave-memory bus and threshold).
[observed/inferred, T13]

## Loop and gain — not in this image (flagged)

The loop (start/end/end-max compare and wrap) and the gain multiply execute **inside the BMC
DSP**. There is no ARM sample-fetch loop comparing a cursor to an end bound, and no ARM
per-sample gain multiply in the playback path — the ARM passes these only as voice parameters.
[observed, T13] An ARM-side float table (full of 1.0 values) is a scalar gain/pan/coefficient
lookup used when computing the values handed to the DSP, not a per-sample mixer. [observed, T13]
The end/end-max/start triple is consistent with a one-shot or forward-loop model, but the exact
loop semantics live in DSP firmware and are unverifiable statically. [inferred, T13]

## Buffer geometry and latency

The DMA descriptor geometry is `{Source, Dest, Count, Curr, Next}` chained, but block/FIFO sizes
and the double-buffer depth are set at runtime in RAM and in the DSP, so they are not statically
determinable. Latency is a function of the DSP block size and the serial-audio FIFO depth, both
outside this image — recorded as opaque. [observed/unknown, T13]

## One sample play (trigger → DAC), with the boundary marked

note-on → resolve PCMT record → DSP driver copies Address/Start/End/EndMax/Sampling/Gain into a
DSP voice via `0x41100000` → **[DSP boundary]** → the BMC DSP fetches PCM from wave memory,
pitch-interpolates, loops on Start/End/EndMax, applies Gain, and mixes voices → chained DMA
streams the mix to the codec/serial-audio FIFO → DAC → amp (DAC/amp enable and mute controls).
DSP-to-ARM refill/complete is signalled by the `0x41100000` status IRQ dispatched to a callback.
[observed, T13]

## Known / inferred / unknown

- **Known (observed):** the PCMT voice fields; the `0x41100000` mailbox/DMA block and its
  descriptor shape; codec/clock bring-up; that the ARM programs voices and services IRQs; that
  the PCMT bank is not read by an ARM sample loop.
- **Inferred:** the exact note-on-to-voice copy; on-demand wave streaming; a one-shot/forward
  loop model.
- **Unknown / off-image:** the per-sample fetch/loop/gain/mix (BMC DSP firmware, uploaded from a
  blob not identified here); the DSP voice-descriptor memory layout and exact register offsets;
  buffer sizes and latency.
