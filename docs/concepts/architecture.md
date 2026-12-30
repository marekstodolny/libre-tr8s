---
title: Compute architecture
summary: How the TR-8S splits work across an ARM application processor, a small panel controller, and a dedicated sound-synthesis DSP.
status: draft
sources: [tr8s-team-update/HANDOFF.md, tr8s-team-update/docs/image-map.md, tr8s-team-update/tasks/done/T13-sample-playback-path.md, tr8s-team-update/tasks/done/T16-rtos-tasks.md, tr8s/analysis/subcpu.md, tr8s/analysis/subcpu_protocol.md, tr8s/analysis/dsp_programs.md, tr8s/analysis/platform_subtraction.md, owner board inspection and photographs (unverified, not fact-checked)]
parent: Concepts
nav_order: 1
---

# Compute architecture

The TR-8S is not a single-processor instrument. Work is divided across three
cooperating processors, and understanding that division is the first thing to get
right, because it sets the hard limit on what owner modifications can and cannot
change.

```mermaid
flowchart TB
    FLASH["boot SPI flash<br/>firmware · kits · patterns"] --> BMC
    NOR["NOR flash, 64 MB<br/>samples"] --> BMC
    SDRAM["SDRAM<br/>working memory"] --> BMC
    SD["SD card"] --> BMC
    MIDI["USB + DIN MIDI"] --> BMC
    subgraph BMC["Roland BMC SoC"]
        CORE0["ARM CORE0 — control<br/>sequencer · UI · pages<br/>files · MIDI/SysEx"]
        CORE1["ARM CORE1 — audio engine<br/>DAC/amp · sample DMA<br/>DSP load · verify · enable"]
        DSP["BMC DSP cluster<br/>master + 6 slaves<br/>per-sample synthesis"]
        CORE0 -->|"voice descriptors<br/>(mailbox)"| DSP
        CORE1 --> DSP
    end
    SUB["panel sub-CPU<br/>STM32, probably L4<br/>buttons · encoders · knobs"] -->|"UART events"| CORE0
    DSP --> OUT["DAC + amp → audio out"]
```

## The three processors

**1. The ARM application processor.** This is the main brain and the part we can
study directly. It runs the firmware image that an official update file installs:
Thumb-2 code for a Cortex-M-class ARMv7-M core, executing from external SDRAM at
`0x60000000`. Everything you normally think of as "the firmware" lives here — the
sequencer, the user interface and page system, parameter handling, file import and
export to the SD card, and MIDI/SysEx. When this project talks about "the image" or
"the firmware we analyse", it means this ARM application.

This application processor is **dual-core**, and the two cores split the work. The
control firmware above — sequencer, UI, pages, parameters, files, MIDI/SysEx — runs on
the first core (**CORE0**). The second core (**CORE1**) is the **audio engine**: it is
released from reset at boot, runs its own firmware image (copied to `0x01100000`, with
its own vector table and stack), and its job is to **initialize the DAC and amplifier,
run the multi-channel sample-streaming DMA, and load, verify and enable the synthesis
DSP programs** (a master and six slave DSP blocks). CORE1 does *not* run the MIDI path.
This split is confirmed by reading CORE1's live image through a read-only extension of
the project's clean-room monitor; see [open questions](../analysis/open-questions.md).

**2. A small panel/housekeeping controller (a sub-CPU).** A separate microcontroller
(an STM32, probably of the L4 family) reads the front panel. Its own firmware is carried
*inside* the ARM update payload as a flat blob and is flashed to the sub-CPU over a
serial (UART) link during an update. It is the **panel controller**: it scans buttons
and encoders, reads the knobs, faders and pressure pad through its analog-to-digital
converter, and reports them to the ARM over one UART. It has no audio block. (See
[Sub-CPU](../analysis/internals/sub-cpu.md).) Notably, this sub-CPU firmware is
*unchanged* across the releases that added new sound engines, which reinforces that
it is not part of the audio path.

**3. The BMC DSP sound-synthesis co-processor.** The actual per-sample sound making —
fetching PCM, pitch/interpolation, loop handling, gain and mixing — runs on a
dedicated DSP, reached by the ARM through a register/mailbox block at `0x41100000`.
The ARM's job toward audio is to *set up and feed* this DSP: load sample data into
wave memory, program voice descriptors (start/end/loop points, pitch, gain), and
service completion interrupts. The DSP then does the synthesis on its own.

## Who does what

- **ARM application** — sequencing, UI, file formats, MIDI, parameters, and *deciding
  which voice plays with which parameters*. Fully visible in the update image.
- **Sub-CPU** — panel input scanning and housekeeping. Visible as a blob inside the
  update, but peripheral to sound.
- **BMC DSP** — the drum-synthesis engine itself. It runs off the ARM core, but it is
  **not** wholly absent from the update image: an ARM-side DSP-driver module staged at
  boot carries the DSP's **operational program** as data payloads in-image, which CORE1
  copies into the DSP apertures and verifies at boot (see open unknowns below). The
  separate external region holds wave/sample data, not DSP code.

## Why this matters

Because the synthesis engine runs on the DSP and is not part of the code we can see or
modify through the normal update path, there is a firm ceiling on owner modification:
you can change *everything the ARM controls*, including how and with what parameters a
voice is triggered, but you cannot replace the sound-generation algorithm itself. The
[scope and ceiling](scope-and-ceiling.md) note develops this consequence.

## What we observed vs. what we infer

- **Observed.** The ARM image executes from `0x60000000`; it drives a DSP through
  `0x41100000` and talks to an STM32-class sub-CPU over UART; the DSP-side program
  names appear as a length-prefixed string pool, but nothing in the ARM code
  addresses that pool by pointer, and the associated payload addresses point into a
  flash window *past* the end of the update payload or into a separate address space.
- **Inferred.** The sub-CPU is a panel/UI controller (from its peripheral set and its
  stability across sound-engine releases). On where the DSP program lives the picture has
  since sharpened (see the open unknown below): a substantial ARM-side DSP-*driver* module is
  staged in SDRAM at boot and carries program **data payloads** inside the update image, while
  a separate external region holds different bytes.

## Board hardware (unverified owner observation)

> **Status: unverified.** This section is an **observation** made by the project owner from
> inspecting the physical main board and from board photographs. It has **not been
> fact-checked** against datasheets, service documentation, or a second unit, and nothing else
> in these docs depends on it. Treat every line as "reported", not "established".

| Item | Reported | Notes |
|---|---|---|
| Main board | assembly `5100058834` | Marking read from the board. |
| Sound/DSP chip | Roland "BMC" part `5100040716`, BGA package | Also described as the supervisory/UI part in the owner's notes; that role split is **not** verified here and may not match the three-processor picture above. |
| Sample storage | Spansion `S29GL512S10TFI01`, 512 Mbit (64 MB) parallel NOR flash, TSOP56 | Reported to hold the bootloader and system too, but those are in a separate boot SPI flash (see [recovery updater](../analysis/internals/recovery-updater.md)). This part holds the factory and user samples (see [sample storage](../analysis/internals/sample-storage.md)). |
| Working memory | ISSI `IS42S16160G-7TL`, 256 Mbit (32 MB) SDR SDRAM, 143 MHz class | One package on the rear; a matching one reported on the front. |
| Storage / I/O | SD card slot wired to the main chip; USB-B (audio + MIDI); 5-pin DIN MIDI, opto-isolated | Panel and LEDs reported to connect over three flat cables. |

Practical consequence, if the flash part is as reported: it is a TSOP56 package, so reading
or reprogramming it outside the normal update path would need a flash programmer on the part,
so the manufacturer's update path (see [safety and recovery](../guides/safety-and-recovery.md))
is the practical route for owners. No flash dump exists in this project today.

## Open unknowns

- The exact serial framing on the ARM↔DSP mailbox and the DSP voice-descriptor memory
  layout are only partially recovered.
- Where the DSP program lives is now **settled**: the DSP's *operational* program ships
  **inside the ARM app**. The synthesis microcode is a **marker-framed program bank** that
  sits within the ~1.2 MiB DSP-platform driver module the reset path stages to SDRAM (its
  per-voice open/close framing is intact and self-consistent). The external flash window
  (CRC-checked at boot) holds *different* bytes — wave/sample storage, not DSP code.
  Separately, CORE1 carries a small `{name, aperture, size}` table that enumerates the DSP
  program windows (`0x41_xx_0000`); a routine in the CORE1 image copies each program into its
  window — `write(dsp, offset, source, length)`, an aligned host→DSP byte copy — and a companion
  verifier reads it back and compares. The loader **copies bytes; it does not execute or decode
  them.** The consequence worth stating plainly: what each microcode instruction *computes* (the
  per-opcode **semantics**) is **not in the update image** — it lives in the DSP core's decoder, and
  recovering it needs **measuring the DSP on hardware**, the route the Roland **SYSTEM-1/SYSTEM-8**
  project used on the same silicon before building custom engines. The instruction **structure**
  (boundaries/length/class) is separate: the microcode bytes are in the image, so the structure may
  be statically recoverable (an early derivation walks the bank, not yet verified). The cross-check
  fits — **container, markers and naming vocabulary are shared** (same silicon lineage) while the
  **instruction-word layout diverged**. See the [open questions](../analysis/open-questions.md).
