# How the emulator works

`tr8s` runs the TR-8S's v3.00 firmware, which you supply. Two emulated ARM cores execute it, and six emulated DSPs execute the
sound programs that it loads into them. We wrote the chips around them, and none of the TR-8S's features: patterns, menus,
kits and effects all come from the firmware.

That is why it's built this way. A model of a chip is small and can be checked against what the firmware expects of it, while
a copy of the features would be a second TR-8S to write, and would never quite sound or behave like the first.

This page describes our code. What we learned about the real hardware is in the [hardware notes](hardware.md). To change
something, see [Debugging and extending](developing.md).

## The parts

```text
        tr8s-app (window, panel, live sound)     tr8s (command line)
                      └──────────────┬──────────────────┘
                                  Machine                  machine.rs
                   ┌─────────────────┼──────────────────┐
                 Cpu 0             Cpu 1               Bus            cpu.rs, exec.rs, decode.rs; bus.rs
          panel, sequencer,     voices, DSP       ┌─────┴─────┐
          MIDI, files           loading          RAM          Io      io.rs
                                                    ┌─────────┴──────────┐
                                                 devices                Dsp       io/*.rs; dsp/*.rs
                                    flash, SD, USB, serial, DMA,      DSP0–DSP5,
                                    timers, LCD, lights, panel        recordings player
```

| Crate | What it is |
| --- | --- |
| `tr8s` | The library `tr8s_emu`, with the machine and no window or audio device, and the `tr8s` command |
| `tr8s-app` | The Mac app. It runs one `Machine` on its own thread |
| `usb-device` | A sound device for the Mac, in C. The app sends it the 14 USB audio channels, for other programs to record, and takes the 8 they play |

## Starting

`Machine::new(image, flash)` puts the image at `0x60000000` in emulated SDRAM and starts core 0 there, as the boot
loader would. The boot loader itself isn't run, as it isn't part of the image. `flash_for` builds the 16 MB boot
flash: a dump if there is one, otherwise the empty memory, with the image and a version trailer in their places.

The empty memory is made in `empty.rs`. The firmware complains at every start unless each of its five stores there is valid, so
that file writes valid ones, with plain kits and empty patterns of our own.

Core 1 waits in reset. Core 0 copies core 1's program into RAM, then releases it through a register, and the
machine starts it from the vectors at `0x01100000`.

`firmware::image` accepts a main image, or an update file such as usbdiag's or The Construct OS's. Roland's own update files are refused.

## Time

Time is a count of CPU cycles, `Machine::now`, at 180 million a second. Every instruction counts as **one
cycle**, which real ones often aren't. So the sequencer's tempo is right, because timers set it, but how long the
firmware takes over a piece of work is only roughly right. Don't use the emulator to measure how fast code
would run on a TR-8S.

`Machine::run` repeats one step, called a quantum:

1. Core 0 runs for 200 cycles, then core 1 runs the same 200. If a DSP sample ends within them, both cores stop at
   that edge first, so neither gets a sample ahead of the other.
2. Devices catch up in `Io::poll`: DMA moves data, serial bytes arrive, timers fire.
3. Interrupt lines that changed are passed to both cores.

A write to most device registers also polls the devices at once, because the firmware expects an acknowledged
interrupt to drop before its handler returns. The cores interrupt each other with the SEV instruction, which
raises interrupt 6 on the other one.

When both cores are asleep, the clock jumps to the next timer or device event. Each device says when that is with
`next_event`.

The firmware often waits without sleeping: it reads a flag over and over, until an interrupt or the other core sets
it. `skip.rs` recognises such loops, one of them by a checksum, and works out their turns instead of doing them, up to
the end of the time slice. The result is the same, which a test checks. Without this, the screen saver, starting, and
changing kits would take more time than there is, and the sound would get rough.

Nothing in the machine reads the Mac's clock. The same files, controls and times give the same run every time, which
makes `--replay` and most of the tests possible. The app is what holds the machine to real time.

## Memory and registers

`Bus` handles every address. RAM is four regions in one block of memory, listed in `bus::RAM`. Decoded instructions
are cached for each halfword, and a write to code drops them. That matters because the firmware copies code
into RAM and runs it there.

Everything else goes to `Io`, which finds the device for the address. A register that no device claims behaves
as **plain storage**: reads return the last value written, or zero. Each use is counted, with the
program counter behind it. That is why an unknown register rarely stops the firmware, and why the inspector and
`--io` can list what isn't modelled yet. It also means that a wrong answer can go unnoticed, so look there first
when something behaves oddly.

| File in `src/io/` | Device |
| --- | --- |
| `serial.rs` | Serial channels, which lead to MIDI, the LCD, the lights and the panel processor |
| `panel.rs`, `lcd.rs`, `leds.rs` | What is at the other end of four of them |
| `flash.rs`, `nor.rs` | Boot flash (kits, patterns, settings) and sample flash |
| `sd.rs`, with `../card.rs` | SD card controller, and the card in it |
| `usb.rs`, `usb/host.rs`, `usb/midi.rs` | USB controller, and the simulated computer on the cable |
| `dma.rs`, `pl080.rs` | The DMA controllers |
| `tempo.rs`, `timer.rs` | The sequencer's clock, and a timer used while USB starts |
| `midi.rs` | A MIDI clock source for MIDI IN |
| `triggers.rs` | Pulses on TRIGGER OUT and the ASSIGN OUT jacks |

GPIO pins, the CRC engine and the cycle counter are small enough to live in `io.rs`.

## Processor code

`cpu.rs` and `exec.rs` interpret the cores' code, an instruction at a time. That is plenty for v3.00, whose cores mostly
sleep. The Construct OS mixes its sound in them and never rests, so on Apple silicon `arm.rs` translates the code to ARM64,
in blocks that jump straight to one another.

The interpreter is the reference. It still does whatever isn't translated, one instruction at a time: anything that reaches
a device, writes to where code was read, or isn't plain computing. A block runs only if it fits in what is left of the
core's turn. Otherwise a second copy of it counts every instruction, so a turn ends exactly where it would have.

Two tests compare them: one with a million short runs of random instructions, and one with both firmwares, after every turn.
`--no-jit` runs only the interpreter, and so do the `probe` feature and other computers.

## Sound

The DSPs run at 96,000 samples a second, one sample for every 1,875 CPU cycles. `Dsp::poll` works out how many
samples are due and runs them. Live DSPs may fall up to 1 ms behind and then do many samples at once, as single ones can't
be shared among threads. They catch up at once when a core reads their data memory.

What the firmware writes waits in a list with its sample (`side.rs`), and each pair of DSPs takes in its own part when it
gets there. So every write lands at the right sample, however far behind the DSPs are. That matters most when a kit
changes, which takes some 20,000 writes in 20 ms. The DSPs keep their own copy of the registers for this, as the firmware may
already have changed them again.

For each sample, in order:

1. The recordings player (`player.rs`) reads the sample flash for up to 176 voices.
2. Sound from EXT IN and from a USB computer goes to the words where the programs expect it.
3. DSP0 to DSP5 run their programs. What one sends another arrives a sample later.
4. DSP5's output words become MIX OUT and ASSIGN OUT 1 to 6, in `Audio::out`.

`Audio::on` switches all this off, which is the default. The firmware runs just the same without it, much faster,
but in silence. The ASSIGN OUT trigger pulses and USB audio need it on.

There are three ways to run the same programs:

| Way | Used for | How exact |
| --- | --- | --- |
| Interpreter, `exec.rs` | `--no-jit`, and any Mac without Apple silicon | The reference |
| Translated to ARM64, `jit.rs` | `--wav` on Apple silicon | The same, bit for bit; a test compares them |
| Live, `live.rs` | The app, and `--live` | Differs in the last bits, and leaves samples out when the Mac is too busy |

Live mode runs the DSPs in pairs, up to 17 samples at a time, because all six programs together don't fit in the
processor's instruction cache. When there isn't time for every sample, `stretch.rs` fills the gaps and
`tail.rs` fades what would hang on after STOP. The
[hardware notes](hardware.md#live-sound-differs-from-the-exact-rendering) list what that changes.

In the app, two more threads help, one pair each (`crew.rs`). They take up to a quarter of a core more in all, but
one thread alone is close to its limit on the heaviest patterns. The delays between pairs
leave room for that, so the sound is the same whoever does what, which a test checks.

DSPM, a seventh DSP, is loaded and checked but not run, because v3.00 gives it nothing to do in normal use (likely).

## The app

`tr8s-app` has two main threads. The window's thread draws and handles clicks. The "firmware" thread owns the
`Machine`, and nothing else touches it:

- The window sends `Command`s: a button, a knob, a card, EXT IN.
- The firmware thread publishes a `Frame`, which is all the panel shows, and `Details` for the inspector.

| File in `tr8s-app/src/` | What it does |
| --- | --- |
| `engine.rs` | The firmware thread, its commands and what it publishes |
| `panel.rs`, `lcd.rs`, `theme.rs` | The front panel |
| `hands.rs`, `keys.rs` | What holds each button down, and the keyboard with every combination |
| `files.rs`, `recent.rs` | The three files a run starts from, and what was opened before |
| `inspector.rs` | Diagnostics |
| `settings.rs` | The Settings window, and what the app remembers |
| `live.rs`, `sound.rs` | Live sound, and playing back a recording |
| `keeper.rs` | Keeps what the firmware saves, for the next run |
| `midi.rs`, `input.rs` | The MIDI IN port, and the Mac's sound input for EXT IN |
| `usb_device.rs` | Passes USB audio to the sound device in `usb-device` and from it |
| `agents.rs`, `agents/` | [MCP for agents](agents.md). `bridge.rs` is the program they start, which passes calls to the app over a socket. `tools.rs` is what they can do, on the window's thread |
| `log.rs`, `report.rs` | The log that `--replay` reads, and the problem report made from it |
| `awake.rs` | Keeps the Mac awake while the TR-8S plays |

The USB MIDI ports are in the library, in `mac.rs`, because `tr8s usb` uses them too.

## Files are never changed behind your back

A run works on copies of the firmware and dumps. What the firmware writes to its two flash chips is tracked by block,
and `memory.rs` stores just those blocks in a separate `.tr8smem` file. That file names the boot flash dump it
belongs to by checksum, so it can't be applied to another one. SD card images work the same way: writes stay
in memory until you save them.

## What isn't real

The [README's table](../README.md#what-runs-and-what-is-modelled) says how each part is done. These limits matter most:

- **Timing of code** is approximate, as above.
- **The boot loader, the panel processor's firmware and the updater** don't run, so installing an update can't
  be tested here.
- **Unknown registers** act as storage.
- **Working in the emulator doesn't make a firmware safe to install.** The models are as good as v3.00 and
  usbdiag needed them to be, and other code may rely on something they leave out.
