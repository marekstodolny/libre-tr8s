# The `tr8s` command

Runs firmware without a window, for tests, recordings and finding faults. Build it in `tr8s` with
`cargo build --release`, which makes `target/release/tr8s`.

```sh
tr8s boot FIRMWARE [MS] [options]    # run for MS emulated milliseconds, 1000 if left out, then report
tr8s usb FIRMWARE [--flash F] [--nor F]    # run at real speed with USB MIDI joined to the Mac, until Control-C
tr8s bench FIRMWARE [--flash F] [--nor F]   # what live sound costs on this Mac
```

`FIRMWARE` is a main image, or an update file such as usbdiag's. `MS` has to come straight
after it. A misspelt option is ignored without a message, so check the spelling if one seems to do nothing.

The examples below use these names, set in `src/emulator/tr8s-emu`. The two dumps are your own, and optional:

```sh
IMAGE="$PWD/files/firmware.bin"
FLASH="$PWD/files/boot-flash.bin"
NOR="$PWD/files/sample-flash.bin"
cd tr8s
```

This plays pattern 1-01 and records it. v3.00 shows its first pattern after about three seconds, so give it
four before the first control:

```sh
target/release/tr8s boot "$IMAGE" 9000 --flash "$FLASH" --nor "$NOR" --at 4800:tap:START --wav out.wav:4700
```

## Files that go in

| Option | What it does |
| --- | --- |
| `--flash FILE` | Boot flash dump, 16 MB: kits, patterns and settings. Without it the memory is [empty](architecture.md#starting) |
| `--nor FILE` | Sample flash dump. Without it, recordings are silent |
| `--memory FILE` | Go on from what an earlier run saved there, and save to it at the end. The file may not exist yet |
| `--sd IMAGE` or `--sd blank:MB` | Put in an SD card, or an unformatted one |
| `--ext-in FILE[:MS]` | Play a WAV file once into EXT IN, from `MS` on |
| `--stand-ins` | Play made-up sounds for recordings that the sample dump lacks |

Input files are never changed.

## Controls

`--at MS:ACTION` does something at that time, and can be repeated in any order.

| Action | What it does |
| --- | --- |
| `tap:BUTTON` | Press for 60 ms |
| `down:BUTTON`, `up:BUTTON` | Press or release, to hold one button while tapping another |
| `turn:0:N`, `turn:1:N` | Turn VALUE or TEMPO by N steps; negative turns back |
| `knob:ID:V` | Set a knob or fader to V, 0 to 255 |
| `pad:FORCE` | Hit the pad, 0 to 255 |
| `poke:ADDRESS:HEX` | Write bytes to RAM, as in `poke:2008fbc4:41` |
| `midi:HEX` | Bytes to MIDI IN, as in `midi:99247f` |
| `clock:BPM` | Send MIDI clocks at that tempo from now on; 0 stops them |
| `usb:in`, `usb:out` | Plug in the simulated computer, or unplug it |
| `usb-midi:HEX[:CABLE]` | MIDI from that computer; cable 1 is CTRL |
| `usb-audio:14`, `:2`, `:0` | The computer asks for that many channels, or stops |
| `card:in:IMAGE`, `card:out` | Change the SD card |
| `ext-in:once:FILE`, `ext-in:loop:FILE`, `ext-in:out` | Play a WAV file into EXT IN, or unplug it |

**Buttons:** `1` to `16`, `A` to `H`, the tracks `BD SD LT MT HT RS HC CH OH CC RC`, and `ACCENT`, `START`, `MUTE`,
`MANUAL_TRIG`, `AUTO_FILL_IN`, `MASTER_FX`, `UTILITY`, `COPY`, `CTRL_SELECT`, `SAMPLE`, `INST`, `KIT`, `ENTER`, `WRITE`,
`PTN_SELECT`, `TR_REC`, `MOTION_REC`, `MOTION_ON`, `SUB`, `LAST`, `INST_PLAY`, `INST_REC`, `SHIFT` and `CLEAR`.

**Knobs** go by the panel's own numbers, in hex:

| Track | LEVEL | CTRL | DECAY | TUNE |
| --- | --- | --- | --- | --- |
| BD | 00 | 01 | 02 | 05 |
| SD | 03 | 0c | 0e | 0f |
| LT | 09 | 0d | 0a | 0b |
| MT | 08 | 11 | 12 | 15 |
| HT | 10 | 1d | 1f | 1e |
| RS | 13 | 1a | 1b | 2e |
| HC | 19 | 2a | 2d | 2f |
| CH | 18 | 29 | 28 | 2b |
| OH | 21 | 27 | 26 | 24 |
| CC | 20 | 23 | 25 | 22 |
| RC | 35 | 31 | 30 | 33 |

The rest are ACCENT 04, EXT IN 06, VOLUME 07, delay LEVEL 14, FEEDBACK 16 and TIME 1c, REVERB 17, MASTER FX 2c,
SHUFFLE 32, and the AUTO FILL IN switch 34, whose values 0 to 5 stand for 32, 16, 12, 8, 4 and 2 bars.

`--replay LOG` repeats the controls of the last run in the app's log, `~/Library/Logs/TR-8S Emulator.log`. Give it the
same firmware and dumps, and an `MS` at least as long as that run. MIDI that came
in is repeated too; live sound into EXT IN is not. See [Finding a fault](developing.md#finding-a-fault).

## Files that come out

| Option | What it writes |
| --- | --- |
| `--wav FILE[:MS]` | MIX OUT from `MS` on: stereo, 96 kHz, 32-bit float. Sound programs only run from then, so start a little before the notes |
| `--usb-wav FILE[:MS]` | Plugs in the computer and records the 14 USB audio channels it gets |
| `--sd-save FILE` | The SD card as it is at the end |
| `--flash-save FILE` | The whole boot flash as it is at the end |
| `--dsp-log FILE` | Every write to the DSPs, one a line: sample number, address, value |
| `--dsp-dump FILE` | The DSPs' memory window at the end, `0x41100000` to `0x419FFFFF` |

The WAV is at the DSPs' own level, which is quiet: turn it up in an audio editor. `--live` renders it the way the app
does, and `--live --pace 0.5` as the app does when the Mac can only manage half the samples. `--no-jit`
uses the interpreters of the processors and the DSPs, which are slower and give the same result.

## What it prints

While running, it lists each control and each change of the LCD. At the end it reports:

| Line | Meaning |
| --- | --- |
| `core 0`, `core 1` | Where each processor is. `stop None` means it is still running; anything else is why it stopped |
| `sampled` | The addresses it was seen at most, once a millisecond; 0 means asleep |
| `trail` | The last addresses it jumped from or to |
| `irqs taken` | Interrupts, as number and count |
| `serial 5` | The last bytes sent to MIDI OUT, each with its millisecond |
| `DSPM` | Whether anything asked the seventh DSP to work |
| `usb` | What the simulated computer found, and the MIDI it received |
| `flash blocks written` | What the firmware saved |

With `--wav` it adds how hard each DSP worked, the peak of each output, and any instruction we don't understand.

More can be asked for:

| Option | What it prints |
| --- | --- |
| `--triggers` | Each trigger pulse with its jack, start and length. ASSIGN OUT needs `--wav` too |
| `--lights` | Each change of a light, by number |
| `--codes` | LCD characters outside ASCII |
| `--peek ADDR:WORDS` | Memory at the end, both numbers in hex. Can be repeated |
| `--io` | Registers used that have no model, with counts and the code that used them |
| `--calls CORE:FROM:TO` | Every call that core makes in those milliseconds, outside interrupts. Slow, and long |
| `--dsp-trace DSP:FROM:TO[:AT,AT]` | DSP instructions run in those samples, counted from where the WAV starts. Needs `--wav` or `--usb-wav` |
| `--probe DSP:WORD` | Records one DSP data word, in hex, to `FILE.0.wav`, `FILE.1.wav` and so on. Needs `--wav` |

## Measuring the cost of live sound

`tr8s bench IMAGE --flash … --nor …` says in half a minute what live sound costs, at the app's pace and silently:
without the DSPs, on one thread and on three. `quality` is what the app would reach. Compare the `Gcycles`, as
`time` also depends on what else the Mac is doing. `--patterns 1-01,2-12` chooses the patterns and `--ms` how long each plays.
With `--scan` it plays all 128 stored patterns and lists the most demanding first, in two minutes. Its times are
rough. With the dump's patterns, 2-12 costs the most. With `--kits` it changes kits while a pattern plays, and says for how long
that takes more than its share of the time. The `sound` sum stays the same unless the sound changes.

`--crew` with `--live` shares the DSPs among three threads, as the app does. That changes nothing in the sound.
