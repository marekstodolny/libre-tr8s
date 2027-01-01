# Hardware notes

What the emulator models: processors, memories, USB, SD card, panel, outputs and the sound DSPs. The TR-8S has two ARM
cores that never touch the sound, and six DSPs that make all of it at 96 kHz. The emulator's drums match a real unit's
level within 0.31 dB for 90% of those compared.

An emulator can only show that a model is good enough for the firmware. So here:

- **Confirmed** means that v3.00 depends on it, that a test shows it, or that it matches a recording of a TR-8S.
- **Confirmed by The Construct OS** means that [that firmware](https://lihuelsosa.com/construct/) depends on it. It was
  written by someone else and is released for real TR-8S units, so what it can't do without must be so on the hardware.
  We haven't run it on one ourselves. What it doesn't depend on stays likely or a guess. We found these by reading its machine code and watching
  it run in the emulator. The comments in the source say which part of each is which.
- **Likely** fits everything seen, but something else might too.
- **Guess** is what it says.

“In the emulator” marks results that weren't compared with a TR-8S. Tests are in `tr8s/tests/firmware.rs` unless a
file is named. How the DSPs' instructions work comes from
[roland-plugout-reveng](https://github.com/enorrmann/roland-plugout-reveng), measured on a SYSTEM-8 and a SYSTEM-1,
which use the same chip.

## Processors and timers

| Fact | Confidence | Test |
| --- | --- | --- |
| Two Cortex-M4F cores at 180 MHz | confirmed | `both_cores_start_and_talk` |
| `0x4010B000` counts CPU cycles | confirmed | |
| `0x4003C018` counts at 5.625 MHz | likely | |
| SEV raises interrupt 6 on the other core | confirmed | `both_cores_start_and_talk` |
| Message rings between the cores at `0xE0043000` | confirmed | same |
| Tempo timer `0x40025080`: 90 MHz, 24 ticks a beat, interrupt 163 | confirmed | `playing_moves_the_step_lights_and_sends_midi` |
| `0x40105000` is a CRC-32 engine | confirmed | |
| `0x40024000` is a timer that paces USB's start, interrupt 11, laid out like an Arm SP804, at 90 MHz | likely | |

## Serial, DMA and memories

| Fact | Confidence | Test |
| --- | --- | --- |
| Serial channels at `0x40021000 + n * 0x400`; interrupt `0x17 + 4n` for n < 2, else `0xC0 + 4n` | confirmed | |
| They work as in Fujitsu/Cypress FM4 parts: mode bits 7–5 = 100 select I²C, control bit 15 clears the FIFOs | confirmed | `tr8s/src/io/serial.rs` |
| Channel 0: light driver at I²C address `0xA0`. Channel 4: panel. Channel 5: MIDI. Channel 7: LCD, with `0x40026218` bit 29 as its data/command line | confirmed | tests read the screen, lights and MIDI bytes |
| MIDI IN is channel 5 too, at 31,250 baud with interrupt `0xD5` | confirmed | the `midi_in_*` tests |
| Its interrupt comes at 32 bytes, or once the line has rested for 8 bits. So a note takes about 1.2 ms to reach the firmware, and a long message is read in pieces of 32 | likely | |
| The light driver can be read, at `0xA1`: `0xFE` gives `0xC5` while its page register is unlocked and 0 after | confirmed by The Construct OS, which leaves the lights off otherwise | `the_construct_os_plays_and_lights_up` |
| Audio clock: writing `0x40026018` starts it, and bit 0 of `0x4002601C` says it is steady. That the boot loader does that before v3.00 is a **guess** | confirmed by The Construct OS, which stays silent otherwise | the same |
| Boot flash on `0x40004000`, written by DMA in 32-bit FIFO words | confirmed | `what_write_stores_is_there_after_switching_off` |
| DMA at `0x40001000` and `0x40030000`, interrupt 31 + n; a PL080 at `0x40031000`, interrupt 18 | confirmed | |
| Sample flash behind `0x411000E0`–`E8`, 64 MB, AMD commands, 256 words at a time | confirmed | `a_whole_buffer_of_256_words_is_programmed` |
| It can also be read as memory at `0x10000000`. The emulator lets both cores do that; only core 1 is known to | likely | `usbdiag_answers_over_usb` |
| A DMA channel's software trigger, bit 29, clears when the transfer ends | likely | |
| WRITE stores to the boot flash at once. Starting writes nothing to it | confirmed | `what_write_stores_is_there_after_switching_off` |

### Stores in the boot flash

Patterns, kits, tones, sample descriptions and settings each have one store: a header of 32 bytes, then all the records.

| Store | At | Tag |
| --- | --- | --- |
| Patterns | `0xA00000` | `PTN` |
| Kits | `0xD00000` | `KIT` |
| Tones | `0xD30000` | `TONE` |
| Sample descriptions | `0xD40000` | `PCMT` |
| Settings | `0xD60000` | `SYS` |

The header is eight 32-bit words: a CRC-32 of the rest of the header, the number of saves, zero, the length of the data,
a CRC-32 of the data, `STRG`, a flag, and the tag (**confirmed**). A save rewrites the 64 KB blocks that changed, then
the first block for its header.

What the records hold is in [Kits, samples and memory dumps](memory-formats.md).

Unless all five are valid, v3.00 says “Sys Mem Damaged!” at every start (**confirmed**). `tr8s/src/empty.rs` makes five
valid ones for a run without a dump, so it starts without that message:
`the_empty_memory_starts_without_a_complaint_and_plays`.

### MIDI IN

With pattern channel 10, kit channel 1 and TempoSync AUTO:

| Sent | What happens | Confidence | Test |
| --- | --- | --- | --- |
| Note on, pattern channel | plays its track, softer at lower velocity | confirmed | `a_midi_note_plays_its_track_as_loud_as_it_is_hit` |
| Clock, Start, Stop | tempo follows, and the pattern starts and stops | confirmed | `midi_in_sets_the_tempo_and_starts_and_stops` |
| Program change | with Rx Prog Chg on, the pattern channel picks the pattern and the kit channel the kit | confirmed | `midi_in_changes_pattern_and_kit_once_allowed` |
| A note or program change | comes out of MIDI OUT too | confirmed; that the Soft Thru setting causes it is likely | |

START blinks while the pattern is stopped, so its light alone doesn't show whether it plays.

Not modelled: a full receive FIFO makes the sender wait, where the chip would lose bytes and flag an overrun, and line
errors never happen.

## USB

The device controller at `0x40062000` is modelled in `tr8s/src/io/usb.rs`, and a computer in `usb/host.rs`. Both v3.00
and [libre-tr8s](https://github.com/marekstodolny/libre-tr8s)'s usbdiag work with it.

| Fact | Confidence |
| --- | --- |
| `+08` events: 30 configuration chosen, 29 bus reset, 28 speed known, 27 SETUP. The same bits of `+04` mask them; writing 0 clears | confirmed |
| `+08` bits 16–17 are the speed (1 is full speed), 20–23 the configuration chosen | confirmed |
| `+04` bit 5 holds the D+ pull-up off; `+00` bit 3 resets the controller | confirmed; that the reset bit clears itself is likely |
| Endpoint `n`: control `+100 + 8n`, status `+104 + 8n`, received length `+70 + 8n`, FIFOs `+180 + 4n` out of the device and `+1C0 + 4n` into it | confirmed |
| Status bits 16–23 are events, masked by the same control bits, cleared by writing 0. Endpoint 0: 16 can send, 17 received, 23 stalled | confirmed |
| Writing 1 passes a buffer on: bit 3 sends and 4 releases on endpoint 0; bit 2 sends and 3 releases on the others. Read, they say the buffer is free, or full | confirmed |
| Passing a buffer on also clears its event | likely |
| Endpoint table `+200`: number, direction, type, configuration, interface, setting, packet size from bits 0, 4, 5, 7, 11, 15, 19. Each endpoint has fixed entries | confirmed |
| The controller answers SET_ADDRESS, SET_CONFIGURATION and SET_INTERFACE itself. The last sets a bit in `+17C` | confirmed for the last two; SET_ADDRESS likely |
| `0x40080340` lets endpoint `n` raise interrupt `0x68 + n`, with bit `n − 1`; `0x40080344` holds what is new | confirmed; that it is set once for each new buffer is likely |
| Interrupt 20 is the controller's | confirmed |
| Power on the USB socket is interrupt 2, from pin bit 2 of `0x4005000C`, low with power. `+00` masks it, `+14` picks the level | confirmed; which level is likely |
| Settings after a reset; one buffer for each endpoint | **guess** |

v3.00 shows a computer Roland's own kind of device, `0582:020A`, which needs Roland's driver on a Mac: interfaces 1 and
2 carry audio at 96 kHz, 8 channels to the device and 14 from it, or 2 each way, and interface 3 carries USB-MIDI events
on endpoints 3 and 4. The MIDI has two cables each way (**confirmed** in the emulator, `the_tr8s_carries_midi_over_usb`).
That the second is the port called TR-8S CTRL is **likely**. Notes, clock and START leave on the first.

`tr8s/src/mac.rs` publishes each cable as a pair of CoreMIDI ports. macOS 26.7.5 mutes a virtual source that sends too
much, until it is made again. In packets of 6 SysEx bytes, 1700 a second passed for 40 s and 2000 a second was muted
after 7 s (**confirmed** by measurement). The emulator sends 3000 at once and then 1000 a second.

Tests: `usbdiag_answers_over_usb`, `the_tr8s_carries_midi_over_usb`, `a_note_over_usb_plays_a_drum`,
`choosing_usb_audio_starts_the_audio_bridge`.

Not modelled: full speed, suspend, start-of-frame events and the mass-storage mode.

### USB audio

DSP5 makes all of it: 14 words a sample go to one address, bank 7 `0x1000`, and 8 come from it, always in the same order.
The bridge at `0x40080000` carries them, and the ARM cores only set it up. Modelled in `tr8s/src/dsp/usb.rs`.

| Word | To the computer, `USB Audio` at INDIV | At ASGN | From the computer |
| --- | --- | --- | --- |
| 1, 2 | the same as MIX OUT, left and right | the same | MIX OUT left and right, before VOLUME |
| 3–8 | BD, SD, LT, MT, HT, RS | ASSIGN OUT 1 to 6 | ASSIGN OUT 1 to 6, at half level |
| 9–13 | HC, CH, OH, CC, RC | silence | |
| 14 | EXT IN | silence | |

| Fact | Confidence | Test |
| --- | --- | --- |
| The words to the computer | confirmed | `each_drum_has_its_own_usb_channel`, `an_assign_out_set_to_trigger_pulses_with_its_drum` |
| DSP5 is told where to take words 3 to 14 from at `0x411282E8`: at ASGN the first is 181, at INDIV 124. WRITE, System keeps the choice when switched off | confirmed in the emulator | `separate_usb_channels_stay_after_write_and_switching_off` |
| The words from the computer, and that none of them go back to it | confirmed in the emulator | `what_the_computer_plays_comes_out_of_the_jacks` |
| Samples cross the cable as 32-bit floats at 96 kHz, unconverted | confirmed | |
| Endpoint 13 brings audio in and 14 takes it out, up to 14 frames a microframe where 12 are due | confirmed | |
| The TR-8S's clock sets the pace, and a computer takes its own from what arrives | likely | |
| Two rings lie between: `0x40068000`, 2 × `0x200` bytes, for the 8 channels in and `0x4006A000`, 2 × `0x380`, for the 14 out. Each half holds 16 samples | sizes confirmed; which way each runs is likely | |
| Bridge: `+900` and `+800` hold the channel count above bit 16, for out and in; bit 0 of `+904` and `+804` turns each on, and bit 2 of `+380` runs both | confirmed | `choosing_usb_audio_starts_the_audio_bridge` |

**Compared with a TR-8S.** With faders and VOLUME at the top, ACCENT at 140 and INDIV, each word was compared with all 14
channels of a unit's recordings of 1-01, 1-02 and 1-15. No scaling is needed. The best of the three patterns for each drum:

| Drum | Gain | Left after subtracting |
| --- | --- | --- |
| BD, SD, MT, RS, HC, RC | 0.993–1.000 | 0.2–0.8% |
| LT, HT, CC | 0.96–0.98 | 17–24%; the right channel still fits best |
| CH, OH | | noise, which never repeats; peaks within 1% |

Not modelled: packets, so that the computer gets each sample at once and never loses one; the rings and their delay, some
tenths of a millisecond; the computer's clock.

**On the Mac.** In the app, the 14 channels can go to a sound device for other programs, `usb-device`. Its clock then
sets the pace, as a computer's doesn't with a real TR-8S. The 8 channels come from the same device. They wait 20 ms, as
EXT IN's do, and are cut to fit when the DSPs run only part of their samples.

## SD card

The controller has the register layout of the Toshiba/Renesas SDHI block, with every 16-bit register in its own word.

| Fact | Confidence | Test |
| --- | --- | --- |
| Registers at `0x40005000`; interrupt 47; DMA controller 0, channel 3, through a second window on the data buffer at `0x40003000` | confirmed | `a_card_can_be_formatted_and_a_sample_imported_from_it` |
| `+0x38`: bit 0 response, 2 transfer done, 3 card removed, 4 inserted, 5 present, 7 write-protected | confirmed | `a_card_can_come_and_go_and_be_locked` |
| `+0x3C`: bit 3 data timeout, 6 no response, 8 and 9 buffer ready to read or write, 14 busy | confirmed | |
| `+0x40`/`44` interrupt masks, `+0x48` clock, `+0x4C` block length, `+0x50` options, `+0x1B0` bit 1 DMA, `+0x1C0` reset, `+0x1E4` card power | confirmed | |
| The controller's clock is 39 MHz | likely | |
| The card is powered only in UTILITY and in special start modes, and looked at every 100 ms | confirmed | |
| Format makes FAT16 at 128 MB and FAT32 at 4 GB. It fails at 16 and 64 MB (“Format SDC Err!”) | confirmed in the emulator | `a_card_can_be_formatted_and_a_sample_imported_from_it` |
| An imported 16-bit mono WAV is stored unchanged in the sample flash | confirmed | same |
| Restore brings back samples, kits and patterns from a backup | confirmed in the emulator | `a_backup_can_be_restored` |

Guessed: the card stores each write in 0.2 ms, so backups on a real card take a different time. Not modelled: checksum
errors, worn cards, UHS speeds.

## Front panel

The panel processor talks over a UART. Numbers are hex.

| Direction | Bytes | Meaning |
| --- | --- | --- |
| Panel to main | `B1`/`B0`, 24 × `E0`, `B2`, `FF` | greeting with its version (1.00, build 18) |
| | `80 id state` | button |
| | `90`/`91 id value` | knob or slider, top bit in the first byte |
| | `92 id 40+n` | encoder turned by n |
| | `A0`–`A3` | pad |
| | `FE` | still alive; how often is a **guess** |
| Main to panel | `E0 position glyph` | tempo display |

SHIFT and CLEAR are not in that stream: they are `0x4002621C` bits 17 and 18, active low (**confirmed**). A fully lit
light is 128; slider colours stop at 80 (`a_slider_picks_its_own_colour_in_the_kit_settings`).

The rear power switch is `0x4002620C` bit 9, high when off (**confirmed**; v3.00 then shows “Bye.”). Edits that weren't
stored with WRITE are lost (**likely**).

## Trigger outputs

There are two kinds: the TRIGGER OUT mini jack, which plays its own track (CC + RC), and ASSIGN OUT 1 to 6, which send
triggers for the drums routed to them when UTILITY's Mode is TRIGGER. They work in quite different ways.

| Fact | Confidence | Test |
| --- | --- | --- |
| TRIGGER OUT is `0x40026218` bit 20, low while the trigger is on, for as long as its note: 5.6 to 6.5 ms on plain steps | confirmed in the emulator | `trigger_out_follows_its_track` |
| A level pin for each output is high for NORMAL, low for BOOST or TRIGGER: `0x40026248` bits 14, 15 and 13, `0x40026228` bits 11 and 8, `0x40026260` bits 10 and 11, for MIX OUT and then ASSIGN OUT 1 to 6 | confirmed; that it switches analog gain is likely | |
| ASSIGN OUT 1 to 6 are DSP5's bank 3 words `0x6090`, `0x6091`, `0x60A0`, `0x60A1`, `0x60B0`, `0x60B1` | confirmed for 1, 2 and 4, likely for the rest | |
| A jack set to TRIGGER gets exactly 1.0 for 384 samples, 4 ms, at each hit instead of the drum, which moves to MIX OUT | confirmed in the emulator | `an_assign_out_set_to_trigger_pulses_with_its_drum` |
| Routed to a stereo pair, only the jack whose Mode is TRIGGER pulses; the other plays the drum | confirmed in the emulator | |

- The DSPs make the ASSIGN pulses, and the emulator only recognises them: 1 ms or more at full scale counts as a pulse.
  That rule is ours, and sound clipped for that long would count too.
- TRIGGER OUT goes on 5.7 ms ahead of an ASSIGN pulse and of the drum's sound (**confirmed** in the emulator, BD in 1-01).
  Delays in the converters aren't included.
- That gap depends on when the emulator switches the DSPs on: one start in five tried gave 0.6 ms instead. Unexplained; a
  TR-8S's DSPs are always on.
- The voltages, and whether the jacks invert, aren't known.

## EXT IN

| Fact | Confidence | Test |
| --- | --- | --- |
| DSP2 reads the sockets, once a sample, at bank 3 `0x60C0` and `0x60C1` | confirmed in the emulator | `ext_in_follows_its_knob_and_keeps_its_sides` |
| With Type at MONO each side becomes the mean of both | confirmed | `ext_in_set_to_mono_puts_both_jacks_on_both_sides` |
| Its side chain ducks it under the drum chosen | confirmed | `the_side_chain_ducks_ext_in_under_the_bass_drum` |
| It then gets a strip like a drum's, with gain, pan and sends | confirmed for the reverb send, likely for the rest | `ext_in_reaches_the_reverb` |
| `0x60C0` is the L/MONO jack | likely | |
| ±1 is the converter's full scale | **guess** | |

- MIX OUT has the input upside down (**confirmed** in the emulator). Perhaps the analog input inverts too; that isn't known.
- Mono files go to both sides, as if the L/MONO jack fed R when nothing is in R (**guess**).
- Not modelled: the converter's delay and noise, and what the outputs' BOOST setting does to levels.
- When live DSPs run only part of their samples, pieces of the input are left out, so that the rest stays in tune. That
  is our shortcut.

## The sound DSPs

Six DSPs run at 96 kHz, each with 64 KB of program at `0x41480000 + n * 0x100000`. The firmware reads the programs back
after loading, and finds no errors with this model. A second check, of the delay memory's tables, does report errors:
see [known issues](known-issues.md#the-firmware-reports-verifydrprog-errors-at-every-start).

| Fact | Confidence |
| --- | --- |
| `+0x310` = `0x3…` runs a DSP; the low byte of `+0x318` enables its sections, through flags 24–31 | confirmed |
| Programs call their sections as subroutines, or skip them, on every sample | confirmed in the emulator |
| A zero instruction word ends the sample's work | likely |
| `+0x700`/`+0x704` write program bytes: size in bits 31–28, byte address below | confirmed |
| `+0x400`/`+0x404` do the same with a float converted to an instruction's immediate | confirmed |
| In a section, banks 0 and 1 are relative to address register 5, banks 5 and 6 to register 4 | likely |
| Bus stores at `0x8600` and up go to the next pair of DSPs, those below `0x8400` to the pair before, arriving one sample later | likely |
| Envelopes: 16 bytes each from `0x414A0000 + n * 0x100000`; ramps and timers end in event 8 + n | confirmed |
| Ramp times by code | **guess**: measured on a SYSTEM-1, not here |
| In a multiply with no second product, bit 3 of the first operand word keeps the first product | likely |
| Two multiplies in one instruction both write, also when they have a second product (class `0x080`) | confirmed by the SD of 2-15 |
| The main stereo pair is bank 3 `0x6080`/`0x6081`, written by DSP5 in v3.00 and by DSP4 in The Construct OS | confirmed by both |
| DSP4 and DSP5 have bank 3 words in common: DSP4 passes `0x6040` to `0x6042` to DSP5, which passes `0x6044` to `0x6047` back | confirmed by The Construct OS, whose sound goes that way. v3.00 wasn't seen to use them |
| All of `0x6000` to `0x60BF` is common to those two, no other DSP shares it, and a word arrives a sample later | **guess**: DSP5's word also wins if both change it at once |
| Programs can also be loaded through `0x41460000 + n * 0x100000`, where v3.00 reads them back | confirmed by The Construct OS, which loads them only there |
| `0x41100030` counts samples down, 23 bits | confirmed by The Construct OS, which times its own mixing by it |

### DSPM, the seventh DSP

v3.00 switches DSPM on and gives it nothing to do in normal use, so the emulator loads and checks its program but doesn't
run it.

| Fact | Confidence | Test |
| --- | --- | --- |
| Its program goes to `0x41260000`, through a port of its own at `0x41102700`/`0x41102704` | confirmed | `dspm_loads_through_its_own_port` in `tr8s/src/dsp/mod.rs` |
| It is switched on with `0x41102310` = `0x32000000`, where the six get `0x30000000` | confirmed | |
| It has a table of 8,192 tasks of 32 bytes at `0x41280000`, and takes commands at `0x41102320` | confirmed | |
| No task is posted in normal use | confirmed for what was run | `every_stored_kit_plays_without_stopping_a_processor` |

Tasks and unfamiliar programs are not carried out, but `Dsp::dspm` counts and flags them, and the app's inspector and
`tr8s boot` show that, in case other firmware uses them.

### Where the sound stops

1. **Recordings beyond a dump.** Made-up stand-ins can fill in for what a sample dump lacks.
2. **Two transfers** on DSP5 are skipped, as their meaning isn't known. The report of `tr8s boot --wav` names them.
3. **Level.** Each drum's USB channel on a TR-8S is a third of what DSP5 holds after the kit's gain, for nearly every drum
   compared (**confirmed**). The gain of the analog outputs isn't known.

## Recordings

Hardware plays them, on 176 voices (`tr8s/src/dsp/player.rs`).

| Address, voice `v` | Use | Confidence |
| --- | --- | --- |
| `0x411C0000 + 4v` | Bit 31 starts a voice and 0 stops it. Bits 17–22 fade it out instead, over that many ms, and start nothing | start: confirmed. Fade: confirmed for 32; other times are a guess |
| `0x41184000 + 0x20v` | `+0` bit 8 loops, bit 11 marks a compressed recording, bit 28 plays backwards; `+4` base address; `+8` start, `+C` loop start, `+10` last byte, each relative to the base with 8 fraction bits | start, end and compression confirmed, loop and direction likely |
| `0x411CC000 + 0x20v` | `+4` where the rate comes from, `+C` bits 8 up the bus word it plays to, where voices add up, `+10` level and `+18` rate scale, both with 28 fraction bits | confirmed by the drums' level and pitch on a TR-8S |

- Addresses count bytes of the flash port, `0x10000000` up. Plain recordings are 16-bit, low byte first (**confirmed**).
- Rate source `word << 8` below `0x1000` is a word in a DSP's bank 6, `0x000` up on DSP0 and `0x800` up on DSP1, in
  samples per 1/96,000 s (**likely**). Other sources aren't understood and hold a voice still.
- Most recordings are **compressed** to a byte a sample: the signed step from the sample before, shifted left by a number
  that 16 samples share. For the byte at `a` that number is a half byte at `(a & ~0xFFFFF) + ((a & 0xFFFFF) >> 5)`, low
  half first (**confirmed**: the sounds match a TR-8S's).
- Between samples the player draws a **cubic B-spline** through four of them, 0.0815 ± 0.002 samples ahead of its position,
  and multiplies by 0.7655 ± 0.0005. The rate is cut to 18 fraction bits (**confirmed** against a TR-8S's hand clap,
  leaving 0.3%). Backwards playback wasn't measured.
- The fade is a straight line over 3,072 samples (**confirmed** against a TR-8S's rim shot).
- `tr8s/src/stand_ins.rs` makes a sound for each recording that a dump lacks, from its length, loop, rate, name and
  category. They are ours, not Roland's.

### Compared with a TR-8S

115 of the 128 patterns were recorded from a TR-8S on v3.00 over USB, a channel for each drum, with every fader and VOLUME
at the top. What is left after subtracting the emulator's drum from the unit's, hit by hit:

| Drum | Left over |
| --- | --- |
| 1-15 BD, 1-02 BD | 0.1% |
| 1-15 RS, HC and SD; 1-02 MT and HC | 0.4–0.6% |
| 1-02 SD | 3.9%, unexplained |

All 846 drums of those patterns, on their level (**confirmed** by the recordings; the ACCENT knob's position was not written
down, and 140 of 255 fits best):

| Share of the drums | Level off by at most |
| --- | --- |
| half | 0.04 dB |
| 75% | 0.14 dB |
| 90% | 0.31 dB |
| 95% | 0.68 dB |

26 are more than 1 dB off. What is known of them:

- 4-08 BD and SD and 6-07 BD are the comparison pairing the wrong hits (**confirmed**).
- 2-06 CC changes between the same two levels on both sides, but at other moments (**guess**: an LFO out of step).
- 1-01 RS, CH and CC, 1-04 RC and 1-08 LT, MT and HT go through a frequency shifter whose oscillator never restarts, so the
  level depends on when a hit lands (**likely**).
- 7-11 OH is 4 dB too loud and dies away too slowly, and 4-07 SD is 1.8 dB too loud. Both are faults, unexplained.
- The others have not been looked into.

Hats, claps and other noise differ from hit to hit on the unit too, so only their level and spectrum can be compared.

## Delay memory

The reverb (DSP1), the delay (DSP4) and part of the master effects (DSP5) keep their sound in two memories outside the DSPs.
A DSP reaches them through its bank 2, `0x4000` up (`tr8s/src/dsp/delay.rs`).

| Address, DSP `d`, entry `i` | Use | Confidence |
| --- | --- | --- |
| `0x41440000 + d·0x100000 + 8i` | Small memory's table. Bit 31 of the first word: written, else read. Below it, the address. Bits 20 up of the second word: the bank-2 word. All ones in the address: off | confirmed |
| `0x41444000 + d·0x100000 + 8i` | The same for the large memory | confirmed |
| `0x41100040`/`44`, `0x41100050`/`54` | Fill the large and the small one: `0xC0000000 \| size` | likely |

- Addresses move back one word a sample, so a fixed address is a fixed delay.
- Transfers `rA8y` and `rA9y` read the small and the large memory at the address in register `r`, times 16,384. Three words
  from address register 5 plus `y` get the sample, the one before it, and the fraction between (**confirmed**).
- What a program asks for arrives two samples later (**likely**, from roland-plugout-reveng's measurements).
- At 125 BPM the echoes of a snare come 60, 120, 360 and 960 ms apart where the display says 1/32, 1/16, 1/8D and 1/2
  (**confirmed** in the emulator, `reverb_lingers_and_delay_repeats`).
- The size of the memories is a **guess**: we use 0x20000 and 0x800000 words for each DSP.

## Instructions that the TR-8S needs beyond roland-plugout-reveng

**A sum that is too large stops at the largest number**, 512 − 2⁻²⁰, or its negative (**likely**). The flags still say that it
was out of range.

- libre-tr8s's [instruction set notes](https://github.com/marekstodolny/libre-tr8s/blob/f5221ff83b82caa536e5b328f27de9e23b15ffa3/docs/analysis/internals/dsp-instruction-set.md?plain=1#L56-L58) say so of a TR-8S, as observed, but give no
  example. roland-plugout-reveng measured something else on a SYSTEM-8 and a SYSTEM-1: 300 + 300 gives 88, the remainder of
  512.
- It covers unit A and the multiplier, once for the whole sum: a product may pass 512 on the way. That the
  multiplier does the same as unit A is a **guess**, and so are the flags, which were measured only on the SYSTEM-8 and
  SYSTEM-1.
- Unit B is as measured on those: shifts and bit operations wrap around. What its additions do is not known, and we let them
  pass 512. In the five patterns looked at, they never did.
- The recordings of a TR-8S can't tell which is right. In 19 patterns whose sums overflow, all 14 USB channels are the same
  either way.
- [Live sound](#live-sound-differs-from-the-exact-rendering) gains from it. Without rounding, a level that dies away never
  reaches 0, and its logarithm falls below −512. Wrapped around, that made the live BD of 3-15 differ from the exact one by
  30% of its level; stopping, by 0.005%.

- **Two multiplies with second products**, class `0x080`: both write (**confirmed**). roland-plugout-reveng measured that neither
  does on a SYSTEM-8 or SYSTEM-1. The state-variable filter at DSP0 `6456` to `64c8` steps its band-pass with one. Left out, the
  filter grew until its sums overflowed, and the SD of 2-15 peaked at 11; carried out, it peaks at 0.135, and a TR-8S's at 0.130.
  Its coefficient of −2.17 is damping, and may well be beyond ±2. Only the form whose second product is a plain
  register has been seen. Test: `the_snare_of_2_15_is_not_too_loud`.
- **Noise**, unit B `e`, bits 7–6 `11`, mode 3: one step of a register of 29 bits, held as −1 to 1 with the top bit as the
  sign. It moves right, and when a one falls out it is XORed with the top 29 bits of the CRC-32 polynomial,
  `0xEDB88320 >> 3`. The polynomial's top bits and the sign are **confirmed**: spectra match a TR-8S's from 2 to 35 kHz
  within 2%. The low bits and the length are **likely**. How it leaves 0 is a **guess**.
- **Unit B `c`, mode 0, y field 8 up**: `x · 2^floor(r[y])` (**confirmed**).
- **Division with a numerator**, unit B `e`, bits 7–6 `10`: the numerator is `r[2 · mode]`, or `r[2 · mode + 1]` with y bit
  3 (**confirmed** for one form, by the level of drums with a compressor).
- **Logarithm of zero**, unit B `f`, mode 2: a very low exponent (**confirmed**; −32 is a **guess**).
- **A section starts with its signals at 0** (**likely**). What clears them is a **guess**: we do it when a section runs
  after a sample without it.
- **Condition words** name what they cover by number: the arithmetic units first, then every condition but the last, then
  the transfers. The last condition has no number, as only a later one can name it (**confirmed**). Leaving a condition out
  leaves out both of its choices, which is how a program picks one of three. The tests in `tr8s/src/dsp/decode.rs` show
  the order.

## Live sound differs from the exact rendering

These are our shortcuts, not facts about the device. `tr8s boot --wav` without `--live` has none of them.

- DSPs run in pairs, up to 17 samples at a time, on one thread or three. Bus words going back to an earlier pair arrive 17
  samples (0.18 ms) after they were sent instead of 1. Going forward, timing is exact.
- Rounding to the DSPs' number format is skipped in nearly all sums. On pattern 1-01 the output differs from the exact one
  by 7.8e-5 RMS against a signal of 3.6e-3, mostly in the noise.
- Under load only part of the samples run, always at least one between two writes from core 1, because its triggers last one
  sample. For 5 ms after a trigger all of them run. The DSPs' own filters and decays then take longer; the envelope
  blocks and the sequencer don't. At 50%, 20% and 2% the first drum still starts within 3 ms
  (`live_sound_gets_rougher_but_never_later`).
- While the pattern is stopped, sound fades by 30 dB for each second of samples left out, after the first 0.1 s
  (`tail.rs`), as reverbs and decays would otherwise hang on. A note brings the level back, and it doesn't fade while EXT
  IN or a computer's USB audio is in use. A sound that would go on for ever after STOP fades too.
- The app multiplies the output by up to 32, less for loud patterns.

From START being pressed, the first drum takes 29 ms inside the machine (**confirmed** in the emulator for pattern 1-01
only). Whether the device takes as long hasn't been measured.
