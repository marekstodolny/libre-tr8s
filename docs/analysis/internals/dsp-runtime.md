---
title: DSP program runtime
summary: "How the TR-8S loads and runs its BMC DSP programs — where the program image lives (inside the application image, as a program bank), how voice and effect parameters reach the DSP, and the one substitution path that needs no new firmware delivery."
status: draft
sources:
  - our static analysis of the v3.00 application image (CORE0 main, 0x60000000–0x6026afc0)
  - cross-reference to the same-silicon SYSTEM-8 DSP documentation (BMC DSP, by analogy)
  - the plaintext init-parameter container shipped with the update (data model)
parent: Internals
grand_parent: Analysis
nav_order: 22
---

# DSP program runtime

The TR-8S synthesis and effects run on a cluster of **BMC DSP** cores driven by the main ARM
application. This page maps how a DSP *program* (the fixed microcode that implements a voice or an
effect — the thing our [DSP instruction set](dsp-instruction-set.md) describes) is loaded and
parameterised at runtime, and what that implies for running a program of one's own. It is a map of
the path, not a recipe; several links in it live in firmware we do not have and are marked as such.

## Where the DSP program image lives

**In the application image, as a program bank.** The DSP's synthesis programs ship inside the
decrypted CORE0 application (the ARM member of the update package) as a marker-framed program bank —
*not* in the external wave/sample storage. What is zero-filled at boot is the DSP's own program-RAM
**aperture**: the scatter-load leaves that window as BSS and the loader fills it at runtime by copying
from the in-image bank. The program *source* travels in the update; only the runtime copy lives in the
aperture — which is what earlier made the bank look absent from the update.

That Roland ships DSP programs this way is observable across versions. Firmware **v3.00** added the
CR-78 modelled instruments (and a chromatic 808-bass variant) as **new programs in this bank**: new
program-table labels and voice frames that are absent from v2.51. This is the DSP side of the feature
the [version history](../../concepts/version-history.md) records as "the modelled instruments
themselves are code and wave data" — so a new or changed voice is a change to bytes that live in an
update we can rebuild.

- **observed:** the application image contains the DSP driver's diagnostic strings
  (`CORE1_DSPEnable`, `VerifyProg`, `VerifyDrProg`) as unreferenced rodata — no code in the
  application points at them. The loader that uses them runs on the DSP-cluster (C1) side, not in the
  CORE0 code here (its program memory is boot-staged, but the program bank it loads is the in-image one above).
- **inferred (from the same-silicon sibling):** at boot the loader copies each program block into a
  per-DSP **program aperture** and verifies it by read-back (copy-then-compare); a per-DSP control
  block page-maps the program and an enable step starts the cores. Effects and some voices are
  **slot programs** appended per patch, implying a base load at boot plus per-kit (re)loads.
- **unknown:** the exact TR-8S descriptor-table contents and whether programs are re-loaded on every
  kit change — details that live in firmware structures we do not fully have.

### Confirmed on the running unit

Later on-device probing (see [on-device DSP probing](on-device-dsp-probing.md)) upgraded two of the
"inferred" points above to **observed**:

- **The copy-and-verify is continuous, not one-shot.** The loader re-copies each program block into
  its aperture and re-verifies it on an ongoing basis — on the order of once a second or faster, not
  only at boot. A partial edit poked into a program window is copied back over within about a second,
  so **a running program cannot be persistently changed by writing its aperture**. (observed)
- **The copy source in SDRAM is writable and stable.** The loader *reads* each block's SDRAM source
  and never writes it, so a host write into that source survives the refresh where the same write into
  the aperture is erased. This is the one on-device write that both takes and persists. (observed) It
  applies to data/coefficient and mixer blocks; the running *program* window itself has no single
  static source we could pin, so this lever does not extend to swapping the program wholesale.

Neither of these makes it possible to *change the sound* by memory writes — see
[DSP audio output path](dsp-audio-output.md) for why the output side has no writable buffer, and the
"parameters" section below for why stock voice parameters are held on the CPU side.

## How parameters reach the DSP

There are two distinct layers, and only the second one actually drives the hardware.

1. **The stored data model** (kit/instrument parameters) is *display and storage only*. The kit's
   per-instrument parameter fields (tune, decay, level, gain, pan, the reverb/delay sends, the LFO
   fields, and the model control knobs) are read only by the record serializer, the exporter, and
   the on-screen value formatter. No "apply this kit to the DSP" routine is reachable from them. See
   [parameters](parameters.md) and [preset loading](preset-loading.md).

2. **The live voice-descriptor path** is the DSP driver (`bmc_dsp_drv` in the application image). It
   writes voice descriptors through the DSP **system/DMA control block** at `0x41100000`. For a
   sample voice it pushes the wave-memory pointer set — address, size, start, end, end-max, the
   pitch/sampling increment, and gain — taken from the resident PCM record table. Refill/IRQ status
   is read back from the same control block and dispatched to callbacks in RAM. This is the same
   descriptor set documented in [sample playback](sample-playback.md); this page's addition is that
   the DSP driver is the writer and `0x41100000` is the port.

The driver's write path and the control-block offsets are mapped in the next section. Per-tick
coefficient and level updates (the numbers that change while a note sustains) are written to a
separate parameter/envelope aperture, confirmed in the application image (not just inferred from the
sibling). What remains unpinned is the exact loop that pushes the eight PCM voice-descriptor fields —
the driver's code region is interleaved with a source-filename string pool that defeats a straight
linear read — so that field list is carried at lower confidence until a dedicated pass recovers the
pusher.

## The DSP control block

The driver reaches the DSP cluster through a **system control block at `0x41100000`** and a
**per-DSP control block at `0x41104000 + n·0x1000`** (six slave cores `n = 0..5`, plus a master
block). It does not use absolute addresses for these in the runtime path — each block's base is held
in a RAM pointer table and every field is *base + offset* — so the map below is by offset within a
block. The driver is the same source file (`bmc_dsp_drv`) as the same-silicon sibling, whose own
documentation is the authoritative offset map; the TR-8S specifics below were corroborated in the
application image.

| Offset | Meaning |
| --- | --- |
| sys `+0x04` | enable / clock mask (OR-written; the DSP-enable step sets a wide mask) |
| sys `+0x08` | busy flag (bit 31), polled by the indirect accessors |
| sys `+0x40..+0x48`, `+0x50..+0x58` | DMA set-up for the external and internal **delay** memories (addr / control / monitor-max) |
| sys `+0x100..+0x17C` | an array of (descriptor, value) event slots |
| sys `+0x200` | interrupt enable |
| sys `+0x348` | refill / status (read; drives the refill callback) |
| per-DSP `+0x100..+0x140` | **program (PRG) page map** — sixteen 4 KiB pages, then an enable word |
| per-DSP `+0x200..+0x240` | instruction-page (IPG) map — twelve 1 KiB pages, then an enable word |
| per-DSP `+0x310` | **run / mode** — the "go" write (a run mode in the top nibble) |
| per-DSP `+0x400 / +0x404` | **indirect data-memory port** — write (addr \| size), then data |
| per-DSP `+0x700 / +0x704` | **indirect program-memory port** — the halfword program-load path |

The important structural point: **voice descriptors are not fixed per-voice hardware registers.** A
voice's fields (the wave pointers, pitch increment and gain) are written into the DSP's *data memory*
through the `+0x400/+0x404` indirect port; a voice is placed by its data-memory address, not by a
register-file slot. The whole write path funnels through one primitive accessor (write
`base+0x400 = addr | size<<28`, then `base+0x404 = data`, then poll the system busy flag); a second
accessor does a settle-triple-write for a delay-memory field, and a third does bulk clear/fill that
switches to a DMA descriptor ring above ~64 words. Per-tick coefficient, level and envelope updates
go to a separate **parameter/envelope aperture** (`0x414A0000 + n·0x100000`), written by several ARM
sites — sixteen bytes per parameter id, with a mode/ramp control word — so the live, note-by-note
numbers really do flow ARM → DSP through that aperture, not only inside the DSP.

## The audio path, end to end

Sequencer step or note-on → the kit's instrument selects a **tone id** → the tone resolves to a PCM
record (for sample voices) or a named DSP program (for synth voices) → the DSP driver writes the
voice slot through `0x41100000` → the DSP fetches the wave data, interpolates for pitch, loops on the
start/end points, applies gain and mixes → a DMA descriptor moves the mix buffer to the serial-audio
FIFO → the codec/DAC. Audio runs at 96 kHz; each DSP program runs once per sample. The
[RTOS tasks](rtos-tasks.md) page covers which task drives this.

**Effects are DSP programs selected per kit.** The application image carries a pool of DSP program
*names* — including the delay family we studied (the `Dly…` programs), a compressor, a side-chain,
and a mixer — but the pool is a symbol table only: nothing in the application image indexes it, and
its paired address arrays point into the DSP-side space. By the sibling's wiring, the effect programs
occupy the later DSP cores in the chain and are bound per kit; the exact TR-8S core-and-slot binding
is in the DSP-side image and is **unknown** here.

## The data model that ties it together

The sounds themselves are in the **plaintext init-parameter container** (no key, a simple
compression, CRC-checksummed and rebuildable): a system section, patterns, kits, tones, and PCM
records. A kit record holds, per instrument, a **tone id** (the join key that selects the voice or
DSP program) and the parameter fields above. The tone id resolves to a PCM record (wave pointers) for
sample voices or to a named DSP program for synth voices. Because this container is plaintext and
rebuildable, the *data* side — which sound plays, with which samples and parameters — is fully open;
it is the *program* side (the DSP microcode) that is gated behind the undelivered DSP-side image.

## Reading the stock programs from a running unit

The per-DSP program/data regions are memory-mapped and fall inside the
[live monitor](sysex-live-roundtrip.md)'s read window, so the programs the device is *actually
running* can be read back from a powered unit — a peek, nothing written. Doing so confirms two things
observed here: the per-core regions are **populated at runtime** (the application image leaves them
zero-filled; a live read returns real contents), and the running cores hold **genuine DSP ISA code** —
a read of an effect core's region decodes, through our [instruction-set](dsp-instruction-set.md)
knowledge and the sibling's decoder, into the expected op families (multiply-accumulate, the
coefficient ops, the transfer/port moves, the delay-tap ops). It is the stock synthesis and effect
microcode, in the open instruction set we documented.

One practical detail of the format, now resolved. A flat byte-for-byte read of the aperture does not
decode directly: the program image stores each instruction word's **two halfwords in swapped order**
(an image-layout convention of this silicon, documented for the sibling family). Swap each adjacent
halfword pair back and the stream decodes cleanly into the expected **VLIW instructions** — several
operations packed per instruction word (a register move beside a load, a store beside another load),
exactly the shape our [instruction set](dsp-instruction-set.md) describes. A capture of an effect/VCA
core read this way decoded at roughly two-thirds coverage on the first pass with the sibling's
decoder — a strong cross-check that the open instruction set matches real firmware. The remainder is
**not** unknown operations: the multiply-accumulate and coefficient ops in those words are already in
the modelled set on both sides. It is a framing gap — the sibling's tables were tuned for the
other microcode family, and a mid-capture slice has no declared start or length — so some words are
not grouped into instructions. Closing it is a matter of the family's packet forms and the program's
true bounds (from the on-device descriptor table), not new op semantics.

The other caveat is the clean-room line: those words are **Roland's DSP program**. Reading them on
one's own unit to understand them and to validate our decoder is one thing; they are never
republished. What this repository records is the *capability* (the stock programs are live-readable,
and once the halfword order is undone they are real, decodable VLIW ISA) and what is *learned* from
them in our own words, never the program itself.

This closes the loop the other way from running a program of one's own: we can both compile programs
to this instruction set and read the device's own programs in it.

## What The Construct OS shows

[The Construct OS](https://lihuelsosa.com/construct/) 1.6.2 is a community firmware released for real TR-8S units. It brings
its own DSP programs, so what it can't work without is evidence of how the hardware behaves. It was read, and run in
[tr8s-emu](https://github.com/marekstodolny/libre-tr8s/tree/main/src/emulator/tr8s-emu); we haven't measured any of this
on a unit ourselves. *Observed* here means that Construct depends on it.

- **Programs can be loaded through the paged window** at `0x41460000 + n·0x100000`, with plain word stores. Construct
  loads them only there, and reads them back there to check. It first sets the program page map one to one. [observed]
  v3.00 stores to `0x41480000 + n·0x100000` instead and reads back through the paged window. How stores behave under
  another map is unknown.
- **Programs stay where they were loaded.** In 20 seconds in the emulator, with playing, a kit change and a pattern
  change, Construct loaded its programs once, at the start. If the chip itself undid changes to them, Construct would soon
  go silent on a unit. So the
  [change that was gone within a second](https://github.com/marekstodolny/libre-tr8s/pull/25#issuecomment-8227118101) under
  v3.00 was more likely undone by something in that firmware. [inferred] What does it is unknown.
- **`0x41100030` counts samples.** It goes down by one a sample, 23 bits. Construct works out from it how much sound
  to make. [observed]
- **DSP4 and DSP5 have words of data bank 3 in common.** Construct's DSP4 passes `0x6040`–`0x6042` to DSP5, which passes
  `0x6044`–`0x6047` back. [observed] How far the common area reaches, how soon a word arrives and whether other DSPs
  share it are unknown.
- **Either of those two can write the main outputs**, `0x6080` and `0x6081` in the same bank: DSP4 does in Construct,
  and DSP5 in v3.00. [observed]

## Running a program of one's own

Three levers, of which only the last needs no new firmware-delivery mechanism:

- **Swap a program source block, or patch the loader.** Both live in the DSP-side image, which is not
  part of any update file we can rebuild. Blocked on a DSP-side delivery path we do not have.
- **Write a program into a DSP core at runtime.** The whole control interface above is memory-mapped
  from the ARM side, so a CORE0 agent that can write memory and call a function — exactly what our
  documented [live monitor](sysex-live-roundtrip.md) does — can replicate the driver's own
  bring-up: set the program and instruction page maps, stage the program words through the per-DSP
  **program port** (`+0x700/+0x704`), enable interrupts and the clock mask, and write the run mode to
  `+0x310`. Crucially, the program-load port is itself ARM-mapped, so this needs **neither a reflash
  nor the boot descriptor table** — the program bytes go in through the same port the loader uses.
  This is the natural bridge from our host-side [DSP toolkit](../../dsp/roadmap.md) (which compiles
  programs to exactly these words) to the hardware. The remaining per-core steps (page maps, enable,
  run) are ARM-side and replicable; the one thing that must be gotten right is staging the program
  into the program window through the port rather than assuming the boot copy did it. The risks are
  real and DSP-local: an over-budget program hangs that core until a power cycle, and live-rewriting a
  running program can wedge it mid-write (so an empty program goes in first, the header last). It is a
  power-cycle risk, not a re-flash risk — but, like any change to a running core, a device attempt
  belongs in a session where the unit can be power-cycled, after an emulator check of the ARM-side
  sequence.

The open questions that gate the first two levers — where the DSP-side image is delivered from, the
descriptor table's real contents, and the driver's setter map — are tracked in
[open questions](../open-questions.md).
