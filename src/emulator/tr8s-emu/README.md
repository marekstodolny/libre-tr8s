# TR-8S emulator

Runs the TR-8S's v3.00 firmware on a computer, with sound, lights, MIDI and USB. You bring the firmware: no Roland code,
sounds, presets or keys are here.

- `tr8s/`: the emulator. A Rust library, the `tr8s` command and tests.
- `tr8s-app/`: a Mac app around it, showing the front panel. Uses [Rune](https://github.com/anomalyco/rune).
- `usb-device/`: a Mac sound device that carries the emulator's [live USB audio](#live-usb-audio) both ways.

## What you can do with it

- **Play it.** The whole front panel works, by mouse or [keyboard](#keyboard), with every [button combination](docs/key-combinations.md)
  in Roland's manual, [live sound](#sound), lights and screen.
- **Keep your work.** What you store with WRITE is there [the next time](#saving). Your firmware and dumps are never changed.
- **Connect it.** [MIDI in](#midi-in), [USB MIDI](#usb) both ways, and [USB audio](docs/usb-sound.md) with a channel for each drum,
  to and from a music program.
- **Feed it.** A WAV file or the Mac's sound input goes into [EXT IN](#ext-in), and samples and backups go through an
  [SD card](#sd-card) image.
- **Record it.** Save [what you hear](#sound) as a WAV file, or render it exactly with the [`tr8s` command](docs/command-line.md).
- **Let an agent work it.** Claude Code, Codex and others can use the app [over MCP](docs/agents.md), once you allow it.
- **Look inside.** The app's inspector, a log that can be replayed, and [tools for firmware work](docs/developing.md). It also runs
  [usbdiag](#usbdiag).

## Guides

The app's Help menu opens those marked *.

| Page | For |
| --- | --- |
| This page * | Using the emulator |
| [The app](tr8s-app/README.md) * | Finding your way around the window, its settings and its options |
| [Buttons to press together](docs/key-combinations.md) * | Every combination, by keyboard and by mouse |
| [Sound to and from a music program](docs/usb-sound.md) * | Recording the TR-8S in Ableton Live or another program, and playing into it |
| [Let agents use the emulator](docs/agents.md) * | Setting up Claude Code, Codex or another MCP program, and what it may do |
| [Known issues](docs/known-issues.md) * | What looks wrong, why, and whether it matters |
| [The `tr8s` command](docs/command-line.md) | Every option, control name and line of the report |
| [How it works](docs/architecture.md) | The parts, timing, memory, sound, and what isn't real |
| [Changes](CHANGELOG.md) | What is new in each version |
| [Debugging and extending](docs/developing.md) | Tests, finding a fault, adding a device or instruction |
| [Hardware notes](docs/hardware.md) | What we learned about the TR-8S itself |
| [Kits, samples and memory dumps](docs/memory-formats.md) | What is in the two memory files, byte by byte |

The app needs macOS. The `tr8s` command is developed on a Mac with Apple silicon, where the DSPs run as native code. Elsewhere
it falls back to an interpreter, which is slower and gives the same sound.

## Start

It needs [Rust](https://rustup.rs) and one file, the v3.00 main image. Keep it at `files/firmware.bin`, as git
ignores that folder. From this folder, `src/emulator/tr8s-emu`:

```sh
IMAGE="$PWD/files/firmware.bin"
cd tr8s-app
cargo run --release -- "$IMAGE"
```

It starts with an empty memory: 128 plain kits made of the TR-8S's built-in sounds, and 128 empty patterns at 120 BPM. Press
TR-REC, a track and some steps, then START.

Two dumps of your own TR-8S are optional:

| Option | What it adds | Without it |
| --- | --- | --- |
| `--flash FILE` | your kits, patterns and settings, from the whole 16 MB boot flash | the empty memory |
| `--nor FILE` | the recorded sounds, from the first 11 MB or more of the sample flash | made-up sounds stand in |

Without files the app asks for them. They can also be opened with ⌘O or dropped on the window. Dumps are copied into memory
and never written back; what you store on the TR-8S goes to [a file of its own](#saving). [Kits, samples and memory
dumps](docs/memory-formats.md) says what is in them.

### Keyboard

Every control shows its key on a yellow label. The keyboard in the toolbar, View > Show Keys or ⌘K turns the
labels on and off, and the app remembers which. The Help menu has the same switch, the guides
and Roland's manual. They follow a US keyboard.

View > Show Moves or ⇧⌘K lights up each control as it is worked, for a lesson, a video or to follow an agent: buttons
in yellow, knobs in blue, faders in pink, and VALUE and TEMPO in green.

| Key | Control |
| --- | --- |
| Space | START/STOP |
| 1–8, Q–I | steps |
| ⌥1–⌥8 | variations A–H |
| A to ' | tracks |
| Return, Delete, Shift | ENTER, CLEAR, SHIFT |
| Z X C V B N M , | PTN SELECT, TR-REC, LAST, SUB, MOTION ON and REC, INST PLAY and REC |
| 9 0 - = | KIT, INST, SAMPLE, WRITE |
| O P [ | CTRL SELECT, COPY, UTILITY |
| . / | MUTE, MANUAL TRIG |
| ` ] \ | ACCENT STEP, MASTER FX ON, AUTO FILL IN ON |
| ⌥Return | trigger pad |
| ↑ ↓ and ← → | VALUE and TEMPO |
| ⌥ and arrows | go to a knob or fader; then ↑ ↓ turn it, until Esc |

To press things together, hold the key and press, click or turn the other. With the labels on, the strip below
the panel lists what goes with the button that is down. To hold a button without a finger, right-click it, or
use the toolbar's lock (⌘L) and then press it. It gets a yellow edge, and stays down until it's pressed again,
or Esc is. It stays down through a restart too: hold CLEAR and choose Device > Restart (⌘R) for the factory reset
that a TR-8S offers when CLEAR is held at power-on. SHIFT at power-on does nothing here, as update mode is part of the
boot loader, which isn't emulated.

[Every combination in the manual](docs/key-combinations.md) is listed with how to do it.

### Sound

Sound is live from the start; the loudspeaker button or ⇧⌘M turns it off. On an M2 Max it takes 70 to 90% of
one fast processor core in all, by pattern, shared by three threads. When the Mac can't
spare that, the app runs fewer of their samples and fills the gaps by repeating short pieces: drums stay on
time and in tune but sound rougher, and the toolbar says how much of the full quality is left. The inspector
shows how much sound is kept ready and counts any gaps.

The Mac doesn't go to sleep while the TR-8S plays or records, even with the sound off. Its screen still may.

The circle (⇧⌘R) records what you hear. ⇧⌘P plays it back and ⌘S saves it at the DSPs' own level, which
is much lower than what the app plays. For an exact rendering instead, use the command line:
`tr8s boot IMAGE 9000 --flash … --at 4800:tap:START --wav out.wav:4700`.

### When something goes wrong

Help > Save Problem Report… saves a text file for whoever is to look into it. It has the last five runs from
the app's log: the controls moved, MIDI notes received, what the display showed, how the sound kept up, and the kind
of Mac. It has no firmware, kits or sounds. Nothing is sent by itself. [Finding a
fault](docs/developing.md#finding-a-fault) says how to use one.

### Agents

Claude Code, Codex and other programs that use MCP can work the app: buttons, knobs, screen, settings, files and
recordings. This is off until you turn on Settings > General > Let agents use the emulator, which also has the
command that sets each one up. [Let agents use the emulator](docs/agents.md) says what they can do and what to know first.

### What runs and what is modelled

| Part | How |
| --- | --- |
| Cores 0 and 1: menus, kits, patterns, sequencer, MIDI out, voice triggers | your firmware, run |
| DSP0–DSP5: voices, filters, mixer, limiter | the programs your firmware loads, run; some instruction meanings inferred |
| LCD, lights, serial, DMA, timers, CRC, both flashes, DSP envelopes | modelled |
| Panel processor | modelled |
| Trigger outputs | TRIGGER OUT modelled as the pin that drives it; ASSIGN OUT pulses made by the DSPs |
| Registers without a model | store what is written; the inspector lists them |
| Recordings (909 cymbals, samples) | played from the sample flash dump and checked against a TR-8S. Where a dump ends, made-up stand-ins play, with the real length, loop and rate but not Roland's sound; the inspector counts them and Settings turns them off (`--stand-ins` turns them on for `tr8s boot`) |
| Reverb, delay | made by the DSPs, with the delay memory they use |
| DSPM, a seventh DSP | loaded and checked, not run: its program does nothing and v3.00 gives it no tasks in normal use (likely). The inspector says so if anything does |
| MIDI in | the socket is modelled at MIDI's real rate; the firmware does the rest |
| Kits, patterns, settings and imported samples you store | kept for the next run, apart from the dumps |
| SD card | controller and card modelled; an image file or a blank card, changed only in memory until saved |
| EXT IN | a WAV file or, in the app, the Mac's sound input goes where DSP2 reads the sockets; the DSPs do the knob, MONO, side chain and effects. Full scale is a guess |
| USB: enumeration, MIDI both ways | modelled, with a simulated computer on the cable; its MIDI is joined to the Mac as virtual ports |
| USB audio, 14 channels to the computer and 8 back | DSP5 makes and takes the channels; how they cross the cable is simplified. To a WAV file, or live to and from a Mac sound device |

The LCD's 5×7 letters are ours, as the real ones are inside the display. Colours of single-colour lights
were read off photos. Details: [hardware notes](docs/hardware.md).

### MIDI in

The app opens a port called “TR-8S Emulator” that other Mac programs can send to. The firmware's own
settings decide what it obeys, under UTILITY: as set at first it plays notes on channel 10 and
follows clock, start and stop. To change patterns by program change, turn on `Rx Prog Chg` first.
`TempoSync` at `INT` ignores the clock.

On the command line, `--at MS:midi:99267f` sends bytes, in hex, and `--at MS:clock:140` sends clocks at that
tempo from then on (0 stops them). This plays two bars at 140 and hits the snare:

```sh
tr8s boot IMAGE 9000 --flash … --at 4000:clock:140 --at 4800:midi:fa --at 6000:midi:99267f --at 8229:midi:fc
```

### EXT IN

In the app's Device menu, `Play WAV File Into EXT IN…` loops a file, or drop one on the window. `Use Mac Sound
Input for EXT IN` takes the input chosen in System Settings. The app never opens it before you choose that, and
macOS then asks for the microphone. Use headphones with a microphone, or it picks up the loudspeakers. The sound
arrives some 20 ms late, plus what the Mac's own input and the sound kept ready add. `Unplug EXT IN` ends either.

The EXT IN knob sets the level. The firmware's settings apply: UTILITY, `EXT IN: Type` for STEREO or MONO, and in
the kit's settings (SHIFT + KIT), `KIT:EXT IN` for the side chain, gain, pan and sends. The app takes `--ext-in FILE`.

On the command line, `--ext-in FILE:4800` plays a WAV file once from 4.8 s, and `--at MS:ext-in:loop:FILE` and
`--at MS:ext-in:out` start a loop and end it. Add `--wav` to hear it, as only the DSPs read the input:

```sh
tr8s boot IMAGE 9000 --flash … --ext-in loop.wav:4800 --at 4700:knob:06:200 --wav out.wav:4700
```

WAV files of 8 to 32 bits and any usual rate work. A `--replay` of a run with live input has silence there.

### Saving

As on the device, an edit lasts only once you store it with WRITE: Pattern, Kit or System (the UTILITY
settings). As soon as the firmware has finished writing to its flash, the app saves what changed in
`~/Library/Application Support/TR-8S Emulator`, and it saves the rest when it quits or restarts. Imported
samples are kept too. The inspector shows how it stands under “Your changes”.

- Each pair of firmware image and boot flash dump has a file of its own, so a modified firmware can't
  spoil the kits you use with v3.00. Without a dump there is a file for the empty memory.
- Device > Restart With Original Memory goes back to the dump. Your changes move to a file ending in
  “set aside 1.tr8smem”; open that (⌘O) to get them back.
- File > Save Memory Dump writes the whole 16 MB boot flash, which any firmware can then start from with
  `--flash` or ⌘O. Imported samples aren't in it, as they are in the other flash.
- A save replaces the old file only once it is complete. A file that can't be read is renamed, not deleted.
- When a second copy of the app has the same memory open, only the first one saves, and the other says so.
- `--no-save` starts from the dumps and keeps nothing.

Quitting in the middle of a store, an Import or a Restore finishes it first. For a Restore that can take some 15
seconds, in which the window doesn't respond. `kill` and Ctrl-C do the same as quitting; a second one ends the
app at once.

If the app is force quit or crashes, or the Mac loses power, a store that finished about a tenth of a second
before can be lost, and so is a job still under way. You then have the memory from before it, never half of it.

On the command line nothing is kept unless you ask. `--memory FILE` goes on from that file if it exists, and
saves to it at the end; the app's files work too, with the same `--flash`. `--flash-save FILE` writes the
whole boot flash. This stores pattern 1-01 with step 2 of the bass drum changed; run it again without the
`--at` options to see it's still there:

```sh
tr8s boot IMAGE 10000 --flash … --memory mine.tr8smem --at 4000:tap:BD --at 4500:tap:2 \
    --at 5500:tap:WRITE --at 6500:tap:ENTER --at 7500:tap:ENTER --at 8500:tap:ENTER
```

A `--replay` starts from the memory as it is then. If the app had kept changes, copy its file before the
run to replay it exactly, and give that with `--memory`.

### SD card

The Device menu inserts a card image or a blank 2 GB card, and ejects it. An image can also be dropped on
the window. What the firmware writes stays in memory: the image file changes only if you save over it with
File > Save SD Card, and the Eject item says when there is something unsaved. A card stays in the slot
through a restart, but quitting the app drops unsaved changes without asking.

Images are of the whole card, as `dd` or a card reader makes them. Format a blank card first, under
UTILITY, `SD CARD: Format`. Import, Backup and Restore work as on the device. Format fails on cards of
16 and 64 MB; 128 MB to 32 GB worked.

On the command line, `--sd` takes an image or `blank:MB`, and `--sd-save` writes the result to a file.
Without it nothing is kept. `--at MS:card:out` and `--at MS:card:in:IMAGE` take the card out and put one in:

```sh
tr8s boot IMAGE 9000 --flash … --nor … --sd blank:2048 --sd-save card.img --at 3500:tap:UTILITY
```

The app takes `--sd` too. It logs which card went in, but a replay starts from the image as it is then,
without changes made since.

### Trigger outputs

The app plays no trigger pulses, but the inspector's MIDI tab counts them for each jack. The six ASSIGN OUT jacks need sound on, as the
DSPs feed them. `tr8s boot … --triggers` lists each pulse with its start and length.

### USB

USB starts unplugged. `--at 3000:usb:in` plugs a simulated computer in, `--at 4000:usb-midi:992464` has it send
MIDI bytes to the TR-8S, and what it receives is listed at the end. A `:1` after the bytes sends them to the
second cable, CTRL.

In the app, Device > Connect USB plugs it in, as does starting with `--usb`. Then other Mac programs see the
device's USB MIDI as ports, which the inspector's MIDI tab lists: “TR-8S (emulator)” and “TR-8S CTRL
(emulator)”. The real device's ports lack “(emulator)”. The Mac's own USB has no part in this, so System
Information doesn't list the device, and Roland's driver isn't needed. `tr8s usb IMAGE` does the same
without a window or sound, until Control-C.

macOS mutes a port for good if it sends too much, so long SysEx is held to about 6 KB a second after a
first burst. Clock and notes don't wait for it, except notes behind SysEx on the same port.

In a music program, send notes on channel 10 and clock to “TR-8S (emulator)”, and record from the port of the
same name. While the pattern follows the Mac's clock, the TR-8S sends no clock back. Pausing the emulator
leaves the ports open, but what arrives then is dropped. Run only one emulator with USB connected at a time:
two would have ports of the same name.

`--usb-wav FILE:FROM_MS` plugs the computer in and records the 14 channels it receives: the mix, the 11 drums and
EXT IN. The drums have their own channels only while UTILITY's `USB Audio` is INDIV; at ASGN, as set at first, they
are copies of the ASSIGN OUT jacks. This sets it, then records 1-01:

```sh
tr8s boot IMAGE 9000 --flash … --nor … --at 4000:tap:UTILITY --at 4300:turn:0:12 --at 4500:tap:ENTER \
    --at 4700:turn:0:1 --at 4900:tap:ENTER --at 5100:tap:UTILITY --at 5500:tap:START --usb-wav drums.wav:5400
```

`--at MS:usb-audio:2` changes to stereo and `usb-audio:0` stops it. What a computer plays to the TR-8S works [in
the app](docs/usb-sound.md#play-into-the-tr-8s) and the library (`dsp.audio.usb.play`), but `tr8s` has no option for it.

#### Live USB audio

Music programs on the same Mac can record the 14 channels as they are played, and play into the TR-8S. Both go through a
sound device that you install once. [Sound to and from a music program](docs/usb-sound.md) has the steps, what each
channel carries, and what to do when something is silent.

Sending adds under 0.1% of a core. The emulator itself needs about a whole core at full quality; with less it lowers the
quality of all channels alike, as the toolbar then says.

#### usbdiag

The app and `tr8s` also run libre-tr8s's [usbdiag](https://github.com/marekstodolny/libre-tr8s/releases/tag/usbdiag-v0.6.0), straight from its published update file. From this folder:

```sh
USBDIAG="$PWD/files/usbdiag.bin"    # wherever you put the update file
cd tr8s-app
cargo run --release -- "$USBDIAG" --usb
```

`cargo run --release -- usb` with the same file, in `tr8s`, does it without a window. When the screen says `usb-midi ok`,
usbdiag's own host tool can talk to it from another terminal, here in the root of a libre-tr8s checkout. This needs
[uv](https://docs.astral.sh/uv/), which fetches the MIDI library:

```sh
diag() { uv run --no-project --with mido --with python-rtmidi python -I \
    src/cfw/host/usbdiag_host.py --port 'usbdiag 0.6 (emulator)' "$@"; }
diag ports                # usbdiag 0.6 (emulator), under OUT and IN
diag ping                 # pong: version=0x0503
diag status
diag lcd 1 "hello"        # shows on the emulator's screen
diag reattach             # leaves USB, and is back with usb-midi ok in under a second
```

Always give `--port`: without it the tool takes the first port called usbdiag, which could be a real TR-8S.
“No USB-MIDI port matching” means that USB isn't connected yet. A `memdump` of 64 KB takes about 20 seconds,
because of the limit on SysEx. What usbdiag reads is the emulator's: a register without a model gives what was
last written to it. `nor` and `nordump` read the `--nor` dump, and `ff` where there is none.

#### The Construct OS

[The Construct OS](https://lihuelsosa.com/construct/) 1.6.2, a community firmware, runs from its update file too. Open `TR8S_UP.bin`
with ⌘O, or give it to `tr8s`. Its patterns, sound, lights, screen and USB MIDI work, but it is
[too slow to play live](docs/known-issues.md#the-construct-os-breaks-up-while-it-plays): the sound breaks up in the app.
`tr8s boot TR8S_UP.bin 10000 --at 1300:tap:START --wav out.wav` makes a whole recording. Not tried: its files on the SD
card, saving, and USB audio. It can't record EXT IN here.

## Licence

[MIT](LICENSE), unlike the rest of libre-tr8s. That covers everything in this folder, code and
documentation, and gives no rights in Roland's firmware, sounds, manuals or trademarks. `tr8s/src/dsp` ports parts
of Emilio Norrmann's [roland-plugout-reveng](https://github.com/enorrmann/roland-plugout-reveng), under [the same licence](tr8s/src/dsp/LICENSE-roland-plugout-reveng).

This is an independent project, not connected with or endorsed by Roland. TR-8S and Roland are Roland's trademarks, used here
only to say what the emulator is for.
