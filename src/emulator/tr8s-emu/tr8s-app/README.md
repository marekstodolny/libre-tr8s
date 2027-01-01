# TR-8S emulator app

A Mac app that runs the v3.00 firmware and shows a working TR-8S front panel, with live sound. It uses
[Rune](https://github.com/anomalyco/rune) for its window. The emulator is in [`tr8s`](../tr8s).

## Start it

You need Rust and the local firmware files, as in [the emulator guide](../README.md#start), which has the
command to copy. **It plays through the Mac's speakers from the start**; ⇧⌘M turns that off, and
[Settings](#settings) can have it start silent.

For an app with an icon that starts from the Dock, Finder or Spotlight, run `make install` in this folder. It
builds `TR-8S Emulator.app` and puts it in `~/Applications`. The first time, it asks for three
files. Only the firmware is needed, and usbdiag works without the others:

| File | What it is |
| --- | --- |
| Firmware | The v3.00 main image, usbdiag or The Construct OS |
| Kits and patterns | The full 16 MB boot flash dump. Without it the memory starts empty |
| Samples | The sample flash (NOR) dump. Without it made-up sounds stand in for recordings |

Without files on the command line, it starts with those of the last run, until you choose File > Close Firmware.
The folder in the toolbar (⇧⌘O) shows the three again to change them. ⌘O, or dropping files on the window, takes
any of them and finds out which is which. It also takes saved memory, and you can drop `.wav` files for EXT IN or SD
card images. A card image has to end in `.img` or be larger than 64 MB.

The first pattern shows after about three seconds.

## Find your way

| Where | What is there |
| --- | --- |
| Panel | Click buttons, drag knobs and faders. ⌘K shows each control's key; ⌘L or a right-click holds a button down |
| Title bar | How it runs, and how much of the full sound quality the Mac manages; messages, for some seconds; buttons to hold a button, show keys, record, turn sound off, pause, restart, change files and open the inspector |
| Panel menu | The main modes (⌘1 to ⌘8), and holding buttons |
| File menu | Open files, change the three it runs from, or open recent ones again; save a recording, an SD card or a memory dump |
| Device menu | Restart, sound on or off, USB, EXT IN, SD cards, recording |
| Help menu | The guides, Roland's manual, Save Problem Report, and the licences of everything in the app |
| TR-8S Emulator > About | The version and build, which a problem report and the log have too |
| Inspector (⌥⌘I) | **Run:** files, speed, sound, and whether your changes are saved. **MIDI:** ports, traffic and trigger pulses. **Core 1:** the firmware's own messages. **Registers:** hardware we have no model of |

The emulator guide explains each part: [keyboard](../README.md#keyboard), [MIDI](../README.md#midi-in),
[EXT IN](../README.md#ext-in), [saving](../README.md#saving), [SD cards](../README.md#sd-card), [USB](../README.md#usb),
[sound to and from a music program](../docs/usb-sound.md), [agents](../docs/agents.md) and [usbdiag](../README.md#usbdiag).

## Settings

TR-8S Emulator > Settings… (⌘,) has what the app remembers for the next start. It has three tabs: General, Files and Sound.

| Setting | What it does |
| --- | --- |
| Let agents use the emulator | [Programs such as Claude Code](../docs/agents.md) can then work the app. Off unless you turn it on |
| Appearance | Follows the system, or stays light or dark |
| Show keys on the panel | As ⌘K does |
| Show moves on the panel | As ⇧⌘K does: lights up each control as you or an agent works it |
| Play sound when the app starts | Off starts it silent |
| Play through | This Mac, or the [USB audio device](../README.md#live-usb-audio) once that is installed |
| Also play on this Mac | While sound goes to USB |
| Firmware, kits and patterns, samples | The three files that ⇧⌘O shows. A change waits for Restart With These |
| Play stand-ins for missing samples | Some drums, such as the 909 cymbals, are recordings. For those that the sample dump lacks, plays made-up sounds; off leaves them silent. A change waits for the next restart |
| Take sound from music programs | Lets them [play into the TR-8S](../docs/usb-sound.md#play-into-the-tr-8s). Off again at the next start |
| Connect USB when the app starts | As `--usb` does |

With `--no-save` it starts with the usual settings, and changes last until you quit.

## Options

```sh
cargo run --release -- [FIRMWARE] [options]
```

| Option | What it does |
| --- | --- |
| `--flash FILE` | Start from a boot flash dump, 16 MB: kits, patterns and settings |
| `--nor FILE` | Use a sample flash dump, for the recorded sounds |
| `--sd IMAGE` or `--sd blank:MB` | Start with an SD card in the slot |
| `--ext-in FILE` | Loop a WAV file into EXT IN |
| `--usb` | Start with USB connected |
| `--agents` | Let [agents](../docs/agents.md) use the app, this time only |
| `--mcp` | Not the app: what an agent's program starts to reach it. Has to come first |
| `--no-save` | Start from the files as they are, and keep nothing |
| `--help` | List these |

An unknown option is ignored without a message.

## What it keeps

| Where | What |
| --- | --- |
| `~/Library/Application Support/TR-8S Emulator` | What you stored with WRITE, and imported samples ([details](../README.md#saving)) |
| `last opened` and `recent files` in that folder | Which files to start with next time, and those under File > Open Recent |
| Small empty files in that folder, such as `key labels off` | [Settings](#settings) that aren't the usual ones |
| `~/Library/Logs/TR-8S Emulator.log` | Every run with its controls and how live sound kept up, which `tr8s boot --replay` can [repeat](../docs/developing.md#finding-a-fault) |

It never changes the firmware, dump or card files you give it.

## Working on it

[How the emulator works](../docs/architecture.md#the-app) lists the source files. Tests and
[pictures of the window](../docs/developing.md#pictures-of-the-app) are in the developer guide.
