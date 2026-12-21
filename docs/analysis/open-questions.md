---
title: Open questions and reconciled contradictions
summary: The reconciliation pass over the clean-room docs — which writer-flagged contradictions are now resolved (with evidence pointers) and which questions stay genuinely open pending hardware work.
status: draft
parent: Analysis
nav_order: 3
---

# Open questions and reconciled contradictions

This note is the output of a reconciliation pass over the twenty clean-room documents in
`concepts/`, `analysis/formats/` and `analysis/internals/`. Where two documents stated the
same fact, they were checked for agreement; where the writers flagged a contradiction, it was
resolved if the evidence allowed and left open if it did not. Addresses are cited as evidence
only, in keeping with the publishing policy.

## Resolved contradictions

Each row is: the earlier/superseded claim → the resolution now carried in the docs → where the
evidence lives.

- **A plaintext (keyless) custom image "would be decrypted into garbage and never boot" → it boots
  fine; no key is needed to run your own code.** An early working belief held that every flashed
  image must be encrypted with the family key or the loader would mangle it. Retracted: the same
  100%-own bare-metal image was confirmed on hardware to boot **both** as a plaintext (keyless)
  container — descriptor crypto-control word zero, loaded directly with no decryption — **and**
  encrypted. The early blank keyless flashes failed for the same reason the encrypted ones did (a
  missing board-power/rail bring-up stage), not because of the crypto word. So running your own
  firmware needs no decryption key; the key is only relevant to *reading/modifying Roland's* stock
  image.
  Evidence: [Writing a bare-metal firmware](../guides/bare-metal-firmware.md),
  [firmware-image-and-encryption.md](../concepts/firmware-image-and-encryption.md).

- **"Bare code may not execute cold at all" → it does; a from-scratch image runs with no Roland
  runtime.** Many early bare images produced a dark panel with no way to tell *code never ran* from
  *bring-up wrong*. Resolved by the graft-replace ladder (hook the stock boot progressively earlier,
  each rung handing one more stage to our code with the screen as oracle): our code was shown to run
  and drive the LCD even with the kernel hand-off skipped entirely, and then as a standalone image
  entered at `0x60000000`. The missing piece was the board-rail bring-up stage, not the ability to
  execute. Evidence: [Writing a bare-metal firmware](../guides/bare-metal-firmware.md).

- **Section entry `+0x10` is a COUNT, not a type tag.** The values `0x17`/`0x13`/`0x27` once
  read as an export "mode"/type were simply each section's item count; the "single-pattern
  type-`0x1` mode" is retracted. Every doc now says count.
  Evidence: [t8p-container.md](formats/t8p-container.md) (superseded note + entry table),
  [backup-container.md](formats/backup-container.md), [import-path.md](internals/import-path.md).

- **SysEx model byte `0x4E` vs `00 00 00 45`: two engines, and the live one is in the TCM module.**
  The `0x4E` keyed on by the main-image receive path and the `00 00 00 45` in hardware-verified
  captures are not the same byte at different widths — they belong to two independent inbound SysEx
  engines. The real editor/host traffic is served by a second, table-driven engine in the relocated
  TCM module, whose manufacturer-dispatch branches on `0x41`/`0x7E`/`0x7F`/`0x20`. Hardware-confirmed:
  a standard MIDI Identity Request (`F0 7E 7F 06 01 F7`) over USB returns an Identity Reply, and that
  `0x7E` frame is dispatched by this same TCM engine — so it, not the `0x4E` main-image path, is the
  one serving inbound SysEx on the unit. The `0x4E` path is secondary.
  Evidence: [sysex.md](internals/sysex.md) (resolution + hardware confirmation),
  [tcm-module.md](internals/tcm-module.md) (the second engine's location).

- **Header `+0x38` is a CRC-32 over the actual entry-array bytes**, recomputed and verified —
  not "cosmetic" or a "function of the count alone". It depends on every entry's bytes.
  Evidence: [t8p-container.md](formats/t8p-container.md),
  [import-path.md](internals/import-path.md) (step 4, "corrects an earlier 'function of the
  count alone' note").

- **The real `.tsv` writer is near `0x6000F260`; `0x6000E8BE` is the Pattern/Kit List `.txt`
  writer.** The earlier conflation (on the strength of a nearby `tsv` string in shared
  file-dialog code) is corrected consistently.
  Evidence: [export-path.md](internals/export-path.md) (three-writer split),
  [section-engine.md](internals/section-engine.md), [tsv-export.md](formats/tsv-export.md).

- **The shadow/`FACT` restore path is NOT the "sole bank ingress."** A separate direct
  file→live deserializer family writes the live banks, and there is **no shadow→live RAM copy**
  (bounded proof: all 84 memcpy-trampoline call sites decoded, none loads a shadow base and a
  live base together). The "sole ingress" framing is withdrawn everywhere.
  Evidence: [import-path.md](internals/import-path.md) (the reconciliation section).

- **The A–H variation mask is at `+0x30`,** not `+0x6C`. No doc still cites `+0x6C`.
  Evidence: [pattern-record.md](formats/pattern-record.md) (record-header table),
  [section-engine.md](internals/section-engine.md) (display formatter reads `pattern + 0x30`).

- **The PTN step word's sub-step occupies bits 8–10 only; bits 11–14 are reserved** (zero in
  all observed data), and this bitfield **applies to PTN step tracks only** — PRM/motion words
  use a different encoding and must not be decoded with it.
  Evidence: [pattern-record.md](formats/pattern-record.md) (step-word table + caveats).

- **Only the PTN record stride `0x5FB8` has an explicit `movw`+`muls` accessor** (at three
  sites). The KIT `0x520`, TONE `0x24`, PCMT `0x40` and SYS `0x2F0` sections are reached via the
  descriptor table's stride field or by shifts; no explicit KIT stride-multiply is claimed.
  Evidence: [section-engine.md](internals/section-engine.md) (inline accessor family).

- **PCMT `+0x00..0x1B` are zero in ROM presets but populated in a sample-bearing export** —
  both are valid states of the same record; they are not "unused". The two documents that touch
  this now agree.
  Evidence: [kit-tone-pcmt-records.md](formats/kit-tone-pcmt-records.md),
  [sample-playback.md](internals/sample-playback.md).

- **PCMT `+0x1C..0x1F` — two readings of the same four bytes.** The parameter catalog reads
  `Channel` (u8) / `Gain` (u8) / reserved; the wave-container code reads the same bytes as a
  single `u32` format-flags word. Presented as two interpretations of one field, with the
  scalar `Channel`/`Gain` naming as the authoritative semantic. (Surfaced during this pass.)
  Evidence: [kit-tone-pcmt-records.md](formats/kit-tone-pcmt-records.md),
  [wave-samples.md](formats/wave-samples.md).

- **PCMT `+0x20` — `TONE_ID`×4 is primary; the header-constant overlap is noted.** The catalog
  names `+0x20..0x2F` as four `TONE_ID` words; the raw bytes have also been observed to equal
  the container's 12-byte header-id constant plus a small counter. Same bytes; `TONE_ID` is the
  clearer semantic and is primary, with the overlap recorded so a dump is not surprising.
  Evidence: [kit-tone-pcmt-records.md](formats/kit-tone-pcmt-records.md).

- **Processor framing — canonical decision.** The deep analysis finds a third chip (an
  STM32-class panel sub-CPU, flashed over UART and carried in the update), but it does **not**
  move the modification ceiling. Canonical framing: [architecture.md](../concepts/architecture.md)
  acknowledges all three processors (ARM application, panel sub-CPU, BMC DSP); the
  [scope-and-ceiling.md](../concepts/scope-and-ceiling.md) note keeps its hard-wall argument in
  terms of ARM-vs-DSP and mentions the sub-CPU only to say it does not move the ceiling.
  Maintainer note: the repository README still frames the device as ARM+DSP; it may want a
  one-line sub-CPU footnote. That call is left to the maintainer — the README was **not** edited
  by this pass.

- **The kernel real-time offset is never written at run time → the app clock is boot-relative.**
  An earlier reading — "nothing writes the offset", argued from the offset address appearing as a
  literal exactly once — was correct in conclusion but wrong in method (one literal-pool word is
  shared by both the get-time reader and a set-time writer). A store-sink scan, reproduced blind by
  a second disassembler toolchain, settles it: the offset is zeroed twice at boot and the only
  routine that would set it is compiled in but unreachable, so the offset stays `0` and every
  firmware timestamp is elapsed-since-boot, not a wall-clock date.
  Evidence: [kernel-time.md](internals/kernel-time.md).

## Open questions

These are genuinely unresolved and were not forced to a conclusion.

- **Is `0x41100000` one shared second-core host port, or two different things at one address?**
  The main-image NOR-flash driver reaches the sample store through `0x41100000` as an
  address / data / status port (`+0xE0` address, `+0xE4` data, `+0xE8` status), and
  [peripheral-blocks.md](internals/peripheral-blocks.md) records the block as the external-NOR
  controller. Separately, the second-core state map places the DSP voice apertures across
  `0x41100000`–`0x411cc000`, and [sample-playback.md](internals/sample-playback.md) describes a
  block near `0x41100000` as the BMC-DSP mailbox / status interface. The emerging reading is that
  these are the *same* CORE0→CORE1 host port at the base of the second-core aperture window — the
  NOR flash and the DSP both live on the second core, and the main core reaches each through this
  one port — rather than two unrelated peripherals that happen to share an address. [inferred]
  *What would settle it:* follow the TCM flash cluster (`0x0100F700`–`0x0100FB2A`) and the DSP
  voice-program path and check whether they drive the same `+0xE0`/`+0xE4`/`+0xE8` registers or
  distinct offsets within the window; a hardware bus trace would confirm the single-port reading.
  See [peripheral-blocks.md](internals/peripheral-blocks.md),
  [sample-playback.md](internals/sample-playback.md).

- **Does any firmware version expose a reachable set-time path?** In v3.00 the kernel's set-time
  body exists but is dead (no veneer, no caller, no pointer). If another version wires a veneer or
  syscall-table entry to it, the real-time offset becomes settable and timestamps would carry
  absolute time instead of elapsed-since-boot. Not yet checked against other versions.
  *What would settle it:* scan each version's image for a veneer or pointer reaching the set-time
  body's address. Also open statically: a run-time-computed indirect dispatch into it leaves no
  static trace and cannot be ruled out from the image alone.
  See [kernel-time.md](internals/kernel-time.md).

- **Why the firmware says µT-Kernel 2.00.01 when the published source says 2.00.00.** The
  application image prints `micro T-Kernel Version 2.00.01` at start-up. The only public µT-Kernel
  2.0 package we hold (2.00.00, from the TRON Forum) prints the same sentence with `2.00.00`; its
  version text is one string in the kernel's `sysmain.h`. No public µT-Kernel 2.00.01 package was
  found. A regular (non-micro) T-Kernel 2.00.01 is reported to exist, but its start-up text says
  "T-Kernel", not "micro T-Kernel", so it does not by itself explain the string.
  Candidates, none tested: (1) a µT-Kernel patch release that was never published; (2) the vendor's
  own modified 2.00.00 with the patch number bumped; (3) a 2.00.01 that exists only inside a vendor
  board-support package. A fourth reading, that the string was edited without any code change,
  cannot be excluded either.
  *What would settle it:* compare the firmware's kernel with the published 2.00.00 source at the
  structure level (the system-call table, the init sequence, the task and timer control blocks)
  and see whether anything differs beyond the string; check whether a 2.00.01 source package is
  held by another distributor.
  See [rtos.md](../concepts/rtos.md), [tcm-module.md](internals/tcm-module.md); the published source
  is a BYO product (`utk-2.00.00-tree`, see the [artifact catalog](../guides/artifact-catalog.md)).

- **Where the DSP program payload lives.** The DSP voice microcode is not in the ARM update
  image; symbol-pool addresses point past the payload or into a separate address space. Whether
  the bytes live wholly in an external flash window or are compressed inside the ARM app is
  unsettled; current evidence favours external storage. The application's own integrity routine
  (see the boot-time integrity item below) treats a region mapped at `0x10000000` as a store up to
  **64 MiB**, scanning it in 1 MiB steps — concrete evidence for an external window of that size and
  a plausible home for the wave/DSP payload (inferred).
  A later pass tested a sibling product's published DSP layout against our image and found it does
  **not** transfer: the sibling-family program aperture `0x41480000` is absent from our image, and
  the sibling's VLIW instruction markers do not appear in either update member (`App1_Main` or the
  plaintext init-param), by a direct byte search. What our image *does* carry is the DSP **driver**
  side — a module with a six-cores-plus-master name table and a 55-record `{length, destination}`
  program-load array (near `0x6017c39c`) — so the ARM app knows how to *upload* programs it does not
  itself contain. This reinforces external storage (observed; the marker search is a naive one and
  does not by itself prove the bytes are absent in some other encoding).
  *What would settle it:* decode the 55-record load array to see where it sources its programs
  (an external window versus a factory partition), then a hardware flash dump of that region.
  See [architecture.md](../concepts/architecture.md), [scope-and-ceiling.md](../concepts/scope-and-ceiling.md).

  **Update (four-image cross-product, re-derived and blind-verified).** The picture is now sharper.
  On both the TR-8S and TR-6S images the reset path stages a ~1.2 MiB blob from *inside* the image
  (source `0x60116400`) into SDRAM at `0x60C00000` — and the **only** writer of that region is this
  single boot copy; there is no path from the external window into it. [observed; blind-verified]
  The staged blob disassembles as a **coherent ARM Thumb-2 module** — the DSP-*platform* driver (it
  carries an embedded C++ source path, `…/dsp_platform/…/dsp_tr8s_IfxFdrv.cpp`), with the **DSP
  microcode carried inside it as data payloads** (the load array whose destinations sit within the
  staged region). So the DSP program does, in part, ship *inside* the image — as data within an ARM
  module — which **refines** the "not in this image" reading above rather than simply confirming it.
  Separately, an **external `0x10000000` region** (first 1 MiB, CRC-checked at boot) holds *different*
  bytes and is the more likely home of the DSP's runtime program memory. The MC-101/MC-707 images
  stage differently (a DMA engine; separate `C1A`/`C1C` container members), so the arrangement is
  product-dependent. What remains genuinely open — and needs one live read to settle — is which bytes
  are the DSP's *operational* program: the in-image payloads, the external `0x10000000` region, or
  both in sequence.
  *Now cheaper to attack:* a live memory read over SysEx (see
  [SysEx round-trip](internals/sysex-live-roundtrip.md)) can sample the `0x10000000` region and the
  staged `0x60C00000` blob on a running unit without a flash dump, and compare them against the
  in-image payloads.

  **Resolved — the operational program ships in-image (offline, cross-checked and live-confirmed).**
  Two independent pieces settle it. (1) CORE1 holds a small fixed-stride table (a pointer in its code
  resolves the base) of `{name, aperture, size}` records: a name-string pointer, a DSP program
  **aperture** `0x41_xx_0000`, and a window size, grouped as six per-DSP pairs — a **program** window
  and a **DRAM-IO** window each — plus a `0x41_24_0000` tail (the seventh "DSPM" block). This table
  **names and sizes the DSP windows; it does not itself hold or point at the microcode.** Its live
  bytes match the offline decode exactly, and its label pointer resolves (on a running unit) to a flat
  table of program names — `DSP_ENV*`, `DSP_MXM*` — not code. (2) The actual synthesis microcode is a
  separate **marker-framed program bank inside the staged `0x60C0_0000` module** (intact per-voice
  open/close framing, little-endian 16-bit words). So the DSP's *operational* program is the
  **in-image, SDRAM-staged payload** — not the external `0x10000000` window, which is therefore
  wave/sample storage rather than DSP code. **Cross-product check:** the TR-6S v2.00 window table has
  the **same apertures and sizes** with only the name pointers shifted — the aperture map is fixed BMC
  silicon across the family while the program bytes are per-product.

  **The load route is a byte copy into DSP program RAM (resolved).** The microcode is copied into each
  DSP's program-RAM window by a routine in the CORE1 image — `write(dsp, offset, source, length)`:
  it rejects an out-of-range DSP index, requires 2-byte alignment, resolves the destination as
  `program_window[dsp] + offset`, and performs an aligned host→DSP copy (a word loop for small
  lengths, a block copy for larger). It **copies bytes; it does not execute or decode them.** A
  companion verifier reads the window back and compares it to the stored copy. Each program's
  container header also carries its total size and load address, consistent with a whole-program copy.

  **Consequence — the per-opcode *semantics* are not in the ARM image.** What each microcode
  instruction *computes* lives only in the DSP core's own decoder, not in `App1_Main`; recovering it
  needs **measuring the DSP on hardware** (load known microcode, read result registers) — the method
  the Roland **SYSTEM-1/SYSTEM-8** project used on the same silicon before building custom engines.
  The instruction **structure** (boundaries, length, class) is a separate matter: the microcode bytes
  *are* in the image (the program bank), so the structure may be statically recoverable. An early
  derivation — `class = header >> 5`, `length = header & 0x1F`, with a TR-8S-specific **two-word
  transfer body** (where SYSTEM-1/8 uses one) — is reported to walk the whole bank cleanly, but this is
  **not yet verified** and does not by itself yield the semantics. The cross-check against the
  SYSTEM-1/8 toolchain fits: **container, markers and naming vocabulary are shared** (same silicon
  lineage) while the **instruction-word layout diverged**. (A second independent BMC-DSP project, on
  the Fantom-0, has demonstrated live DSP program-RAM read/write — the capability this project then
  scoped as a probe.)

  **Update by result — the hardware probe now runs.** The DSP measurement method above has been
  exercised on a TR-8S. Three things are established. (1) **Program-RAM read/write is word-correct:**
  a known program written into a DSP's program window reads back byte-for-byte, and overwriting the
  whole window with an inert program completes and restores cleanly. (2) **The DSP executes an
  uploaded program:** a program placed in the window runs on the next processing tick, and a probe's
  store reaches its target operand slot. (3) **Processing rate is settled: the TR-8S DSP runs at
  96 kHz**, fixed from the firmware's own timing constant. What is *not* yet pinned is the
  **operand-delivery encoding** — the first self-test's store executed but delivered an
  input-independent value rather than the loaded operand, so the mapping between the operand *view*
  used to seed inputs and the register a load actually reads is still being resolved. The per-opcode
  **semantics** therefore remain open, but the apparatus to measure them (load known words, run,
  read results, restore) is proven safe and repeatable on real hardware. *(The probe tooling, the
  window addresses and the measured words are machine-local and are not published; only the
  behavioural conclusions above are.)*

  **Resolved — operand delivery works, and the instruction semantics are now substantially measured.**
  The operand-delivery gap is closed: operands baked into the program as constants are read correctly,
  and results are read at the DSP's result aperture (the earlier input-independent read was looking at a
  volatile projection, not the result channel). With that settled, the instruction classes were swept on
  hardware. The arithmetic, compare/select, multiply-accumulate and conditional families are confirmed —
  including the multiply-accumulate product gate, a Newton-Raphson reciprocal step, and genuine flag-based
  conditional execution — and a few small divergences from the independent open model were pinned
  (transposed absolute-value operands, a complement that is bitwise not arithmetic, non-plain special
  transfer modes). What each class computes is written up, behaviour-only, in
  [DSP instruction set](internals/dsp-instruction-set.md). The **native delay-tap** form is now
  resolved too: sealed on hardware (ring preloaded with a known ramp through the firmware accessor), it
  returns the ring sample at the integer part of the tap address — a raw sample, bit-exact, with no
  hardware interpolation — paired with a ring-address wrap step. One edge remains open: one additive
  variant carries an unexplained fixed bias, and the indexed/paged transfer forms' exact target
  aperture per program is still being pinned against the now-known loader map. *(As before: the
  method, encodings and measured words stay machine-local; only the behaviour is published.)*

  > *Correction note:* an earlier pass of this section stated the ARM "never parses" the microcode and
  > that the ISA "cannot be disassembled from the image", based on emulating a routine later found to be
  > the Drive-effect parameter code, not the loader. The real loader is the CORE1 copy routine above;
  > the accurate claim is narrower — the per-opcode *semantics* need hardware, while the instruction
  > *structure* may be recoverable from the in-image bytes (under verification).

- **Boot-time integrity check — image-level value located; who enforces it is still open.**
  The image-level integrity value is now identified: a **CRC-32 of the whole decrypted application
  image**, carried in the clear `App1_Main` header at `+0x50` (verified — it equals the zlib CRC-32
  of the decrypted v3.00 payload; see [update-container.md](formats/update-container.md)). It sits
  **outside** the encrypted payload, so only a stage holding the decrypted image can compute and
  compare it. The application image **does not check itself**: its entry path at `0x60000000` was
  traced (observed) and does only core setup, a DMA scatter-load, a `VTOR` write and a branch to the
  reset handler — no CRC, hash or compare on that path, and the CRC hardware is untouched there (one
  TCM init call before the hand-off was spot-checked, not exhaustively traced). This fits the
  evidence: one data-only edit, correctly repacked with a recomputed `+0x50`, booted (see
  [debug-menu.md](internals/debug-menu.md)); edits that skipped a correct repack did not.

  The application image does run **one** integrity check of its own, but it targets a **separate
  memory region, not the app image**. A routine reached only through a command/dispatch path (not
  the boot path) reads a store mapped at `0x10000000`: it computes a CRC-32 over the first 1 MiB,
  compares it against a checksum word held in that region, and on mismatch prints a checksum-mismatch
  diagnostic and fails; it then scans the region in 1 MiB steps up to **64 MiB** (observed). The
  store's device identity — e.g. NOR flash holding wave/DSP data — is inferred, not yet confirmed.
  Separately, the image carries a **second** software CRC-32 routine that is **unreferenced** on
  every traced path — dead code (observed).
  **Still open:** whether the boot ROM at power-on or the running updater performs the `+0x50`
  comparison — the ARM image cannot answer it (the decrypt/compare code is not in `App1_Main`).
  *What would settle it:* a boot-ROM dump or a power-on hardware trace.
  See [update-container.md](formats/update-container.md),
  [firmware-image-and-encryption.md](../concepts/firmware-image-and-encryption.md),
  [boot.md](../concepts/boot.md), [safety-model.md](../concepts/safety-model.md).

- **Two- vs three-processor framing.** Resolved for the docs' purposes (see above) but kept
  here as a standing item because the sub-CPU's precise role is an inference from its peripheral
  mix, not a fully traced data path, and the ARM↔DSP mailbox framing is only partially recovered.
  The sub-CPU's update protocol is now documented (see [sub-cpu.md](internals/sub-cpu.md)); what
  remains is its runtime data path to the main processor.
  *What would settle it:* tracing the sub-CPU's runtime messages and the DSP voice-descriptor layout.
  See [architecture.md](../concepts/architecture.md).

- **Is the ARM's second core (CORE1) started, and for what?** — **Resolved.**
  **CORE1 is released from reset, runs, and is the sound-engine core.** The application SoC is a dual-core ARM; a complete CORE1
  image (own vector table, stack `0x2009D0F8`, reset handler) is copied to `0x01100000` at boot. The
  boot path reaches, with no intervening conditional branch, a small MMIO routine (`0x0100CE24`) that
  pulses a per-core run/release latch (`0x40054000`+`0x28` bit0, after writing `0x40051054` and
  clearing a bit of `0x40051058`). CORE0 then **waits on a handshake**: it polls a status word
  (`0x0100CE52`) that only becomes ready once CORE1, from its own boot code, writes two mailbox
  fields. Because the unit boots and responds at all, CORE1 **demonstrably executed** that boot code —
  a held core would wedge CORE0 at the poll (observed chain; proof-by-boot). Separately, the CORE1
  **USB-MIDI / MIDI-RX module is provably dead code** — its constructor, drain and consumer entry
  points have zero callers, pointer references or vector slots — so CORE1 runs its own kernel/boot but
  **not** the MIDI path, which lives entirely on **CORE0** (see
  [SysEx round-trip](internals/sysex-live-roundtrip.md)). The senders and legacy `0x4E` responder in
  the CORE1 module suggest an earlier architecture that ran MIDI there, since consolidated onto CORE0
  (inferred).
  **What CORE1 does (resolved):** it is the **audio / DSP engine**. The running CORE0 can read the
  CORE1 program region directly (confirmed by widening the clean-room monitor's *read-only* window to
  cover `0x01100000` and reading it live on the unit), and the CORE1 image identifies its own role: it
  **initializes the audio DAC and amplifier** and owns their mute/enable; it **runs a multi-channel DMA
  controller** for sample streaming (the long contiguous blocks of interrupt-vector entries are its
  per-channel DMA interrupts); and it **loads, verifies and enables the signal-processing programs for
  three DSP blocks** (a master and two slaves). Its boot sequence self-boots, checks CORE0 is present
  via the mailbox handshake, then enters a main loop and reports "DSP ready"; it carries its own
  version, build number and image checksum. So the division of labour is now clear: **CORE0 is the
  UI / sequencer / MIDI / file core; CORE1 is the DAC + sample-DMA + DSP sound engine.**
  *Still open:* the datasheet names of the release-latch bits (we have functional names only).
  *What would narrow it:* a BMC/ESC2 register map for the latch bits.
  See [architecture.md](../concepts/architecture.md), [sysex.md](internals/sysex.md).

- **The 12-byte `+0x20` "id" field across containers — related forms, algorithm unresolved.**
  Three containers carry a 12-byte field at header `+0x20`: in an export `.t8p` it is a *fixed*
  per-firmware constant; in a PCMT record a same-width field overlaps that constant plus a small
  counter; in the **init / parameter (`.tr8s`) file** the field instead *varies* exactly when the
  preset data changes, and its derivation has not been reproduced. Whether these are the same
  mechanism, and whether the device enforces the init-file value (versus keeping it only as a
  fingerprint), is open.
  *What would settle it:* derive the init-file value from the section bytes (identify the
  hash/checksum), and test on hardware whether a wrong value is rejected. The enforcement half is
  now directly testable with a live memory write over SysEx (see
  [SysEx round-trip](internals/sysex-live-roundtrip.md)): write a wrong value into the loaded
  structure and observe whether the unit rejects or ignores it.
  See [init-param.md](formats/init-param.md), [t8p-container.md](formats/t8p-container.md),
  [kit-tone-pcmt-records.md](formats/kit-tone-pcmt-records.md).

### Roadmap: things to try next

Not questions about the device so much as experiments, in rough order. Each one is a hypothesis
until it is run and its result written down.

A new capability changes what several of these cost: a **live memory read/write over USB-MIDI SysEx**
now works on a running unit (see [SysEx round-trip](internals/sysex-live-roundtrip.md)). Reads that
previously implied a hardware flash-dump are now one-shot live reads *within the monitor's allowed
windows* (SDRAM `0x60000000–0x60FFFFFF`, TCM `0x01000000–0x0104FFFF`, SRAM). The staged `0x60C00000`
blob has been read this way and **matches its in-image source byte-for-byte** (the boot copy is
confirmed live). The DSP `0x10000000` region and **CORE1 RAM (`0x0110xxxx`) are *outside* that window**
— the current monitor NAKs them; reaching them needs a wider read window or a CORE1-side hook (see the
CORE1 item above). Enforcement questions (the 12-byte id field) are testable with a live write where
the target is in-window. Prefer a live read to a flash where it applies.

**DSP program runtime (Phase 2).** With a complete host-side [DSP compiler](../dsp/roadmap.md) in hand,
the question turns to running a program of one's own on the device. The path is mapped in
[DSP program runtime](internals/dsp-runtime.md); the open threads, in rough value order:

1. **Where is the DSP-side (C1) image delivered from?** It is not in any update file we can rebuild;
   the DSP program and loader live in a separate on-device component. Is there a second update
   component for it, or is it only ever written by a factory flash? This gates the image-level
   substitution levers. (Needs a survey of all update packages and a full flash dump — the dump
   already captured on a unit is the right artifact.)
2. *(resolved)* **The DSP control block (`0x41100000`) is mapped** — the per-DSP program/instruction
   page maps, the run/mode "go" word, the indirect data port (`+0x400/+0x404`) and program port
   (`+0x700/+0x704`), and the driver's write primitives. Written up in
   [DSP program runtime](internals/dsp-runtime.md). Still open within it: the exact loop that pushes
   the eight PCM voice-descriptor fields (the field list is carried at lower confidence), the numeric
   simultaneous-voice count, and the `+0x348` status-bit encoding.
3. **Validate the runtime-poke substitution lever in the emulator first.** The driver's bring-up is
   now known: page maps → stage the program through the `+0x700` program port → interrupt/clock
   enable → run mode at `+0x310`, all ARM-mapped (no reflash, no boot descriptor table needed).
   Replicate that ARM-side sequence in the emulator to confirm it does not fault CORE0. The emulator
   does not model the DSP cores, so a full "the custom program actually runs" confirmation needs a
   unit with a power-cycle on hand (an over-budget program hangs a core) — a session with the owner
   present, not an unattended run.
4. **Resolve the per-kit effects-selection path:** how a kit's delay/reverb/MFX binds a named DSP
   program to a core/slot. (In the DSP-side image.) A route just opened: the running programs are
   live-readable (next item), so the effect cores' programs can be captured and compared across kits
   to see which program each slot holds.
6. *(route opened)* **The stock DSP programs are live-readable.** The per-DSP program/data regions are
   in the monitor's read window; a powered unit returns real, decodable ISA code on the effect and
   voice cores (the application image leaves these regions zero-filled, so this is genuinely the
   runtime microcode). **Framing resolved:** a flat read does not decode because the image stores each
   instruction word's two halfwords swapped; undo the pairwise swap and a captured effect/VCA core
   decodes into real VLIW instructions at ~two-thirds coverage on the first pass — a direct cross-check
   that our instruction set matches real firmware. The decoded-as-raw remainder is **not** unknown
   operations (the multiply-accumulate and coefficient ops are already modelled on both sides) — it is
   a framing gap: the sibling decoder's packet tables were tuned for the other microcode family, and a
   mid-capture slice has no declared start or length. Reading a stock effect end to end needs the
   family's packet forms and the program's true bounds (from the on-device descriptor table), not new
   op semantics. The programs themselves are Roland's and are never republished; only what is learned,
   in our own words.
5. *(confirmed)* The per-tick parameter/envelope aperture (`0x414A0000 + n·0x100000`) **is** written
   by the TR-8S application (sixteen bytes per id, a mode/ramp control word) — the live coefficient
   path is ARM → DSP through that aperture, matching the sibling silicon.

1. **Compare the firmware's kernel with the published µT-Kernel 2.00.00 source.** The source is
   already a BYO product (`utk-2.00.00-tree`). Match the system-call table, the init sequence and
   the control-block layouts against the image, and note any difference beyond the version string.
   This settles or narrows the 2.00.01 versus 2.00.00 question above.
2. **Use the debug menu that now opens.** Its dump items write preset and object sections to the
   unit's SD card (see [debug-menu.md](internals/debug-menu.md)). Real-hardware dumps of the same
   data the emulator reproduces would give direct checks for the open questions about the 12-byte
   id field and the preset-data layout.
3. **Code insertion on the live runtime path now works — keep it minimal and emulate first.**
   The first change to run on a unit pointed an existing mechanism at different data, read on
   demand (see [debug-menu.md](internals/debug-menu.md)); at that time code insertion and changes
   to tables read at boot were the cases that had failed. That is now updated by result: a
   **minimal code-cave insertion** has since booted and run on a unit — a short routine placed in
   unused, zero-filled image space and reached by **re-pointing a single existing call** on the
   live runtime path, with no relocation of boot-time tables and the exact patched bytes verified
   in the [emulator](../guides/emulator.md) first. The durable guidance that follows: prefer the
   smallest possible change; place new code in unused space rather than moving anything; redirect
   one existing call instead of rewriting a dispatch table; and emulate the final patched bytes
   before flashing. Changes to tables consumed once at boot remain the fragile case. [observed]
   The live-path hook site, the reply route, the request framing and the dead-ends are written up
   in [SysEx round-trip](internals/sysex-live-roundtrip.md).

4. **Delay tap interpolation — resolved by acoustic measurement.** Whether the stock delay's tap
   interpolates between samples (and how) could not be settled by memory inspection, because the tap
   acts only inside the live audio pipeline. It was instead measured from the **audio output** on a
   running unit, two independent ways (a swept-delay continuity run and an impulse echo-shape run):
   the tap **interpolates sub-sample, linearly** — the delay rides the tempo-derived fractional sample
   count to ~0.01 sample (≈27× tighter than integer-sample snapping), and the impulse echo is a
   two-sample `[1−f, f]` blend at two different delays. This confirms the composable
   `delay_mod_frac` model on hardware. [observed] See
   [delay interpolation](internals/delay-interpolation.md).

5. **DSP audio output path — resolved: it is hardware serial, with no writable buffer.** We looked
   for a memory buffer carrying the final stereo output (which a host could patch to change the sound)
   and found there is none. On a running unit, the one mixer window that reads as the live signal is a
   **read-only monitor** — it tracks the audio but writes to it are regenerated every sample; the cells
   stock code actually stores output to are a different (write-only, hardware-consumed) set; and the
   application only brings up a codec clock/serial block, never a window-to-codec DMA. The audio leaves
   the DSP over its own **serial-audio (SIO) ports**, routed to the DAC in hardware. [observed, with
   the SIO slot/codec detail inferred] So **the sound cannot be changed by writing memory on the output
   side** — the levers are upstream (the program and its source), and the program window self-refreshes
   while stock parameters live CPU-side. See [DSP audio output path](internals/dsp-audio-output.md) and
   [on-device DSP probing](internals/on-device-dsp-probing.md).

### Blocked work (stated, not resolved)

- **Hearing a voice we designed, on the device — blocked by delivery, not by understanding.** The
  instruction set, the delay tap and the output path are all measured; what remains is getting a
  program *we* wrote to run on the unit. On-device peek/poke cannot do it: the output is hardware
  serial (no buffer to drive), the running program window self-refreshes from a source (an aperture
  poke is erased within ~1 s), and whole-window replacement overruns the engine into noise rather than
  adding a clean voice. Making the device play our synthesis means delivering a changed program through
  the device's own loader — a firmware-delivery step this project deliberately does not take.
  **Blocked (by scope).** See [on-device DSP probing](internals/on-device-dsp-probing.md) and
  [DSP audio output path](internals/dsp-audio-output.md).

- **T10 — step-clock internals.** The per-step flam/probability/sub-step emission and the exact
  tempo→pulse-cadence arithmetic sit behind runtime-constructed C++ player vtables
  (`vtable[+0x24]`) that a linear/Capstone scan cannot follow; a decompiler/data-flow tool was
  unavailable in the analysis environment. The transport layer and tick distribution *are*
  mapped. **Blocked.** See [step-clock.md](internals/step-clock.md).

- **T20 — firmware-driven writer end-to-end.** A function-level emulator reproduces the writer
  by hand and produces a byte-accurate container, but the firmware's own top-level per-section
  driver queries a µT-Kernel pattern-store subsystem that only exists once boot initialisation
  runs, which a function-level harness does not do. A fully self-driven, byte-for-byte run is
  **blocked** on modelling that store. See [export-path.md](internals/export-path.md).
