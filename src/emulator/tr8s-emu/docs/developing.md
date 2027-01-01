# Debugging and extending the emulator

Read [How the emulator works](architecture.md) first. The options used here are explained in
[The `tr8s` command](command-line.md).

## Building and testing

Each crate is built on its own. Always use `--release` for tests, which otherwise take far longer.

```sh
(cd tr8s && cargo test --release)
(cd tr8s && cargo test --release --features probe)    # with the hooks for debuggers
(cd tr8s-app && cargo test --release)    # macOS
(cd usb-device && make test)             # macOS; installs nothing
./check-files.sh                         # no firmware, dumps or sounds in this folder
```

None of the firmware or dumps is in the repository. Tests that need one look in `files/`, in `src/emulator/tr8s-emu`:

| File in `files/` | What it is |
| --- | --- |
| `firmware.bin` | The v3.00 main image, SHA-256 `136e07fa…a9c578` |
| `boot-flash.bin` | The 16 MB boot flash of your TR-8S |
| `sample-flash.bin` | The first 11 MB or more of its sample flash |
| `usbdiag.bin` | usbdiag v0.6.0's update file |
| `construct.bin` | The Construct OS v1.6.2's update file, `TR8S_UP.bin` |

If a file is missing, the test prints `SKIPPED` and **still passes**. After a change that matters, check that nothing was
skipped:

```sh
cargo test --release -- --nocapture 2>&1 | grep SKIPPED
```

Some tests with the dumps expect what was in one particular TR-8S: its kits, and pattern 1-01 at 95 BPM. With yours they may
fail though nothing is wrong. The tests of the empty memory need only the main image.

Slow tests are marked `#[ignore]` with the reason. Backup and restore is one:
`cargo test --release backup -- --ignored`. The app has one that quits during a Restore:
`cargo test --release restore -- --ignored`.

`tests/firmware.rs` boots the firmware and checks what a person would notice: the screen, lights, MIDI and sound. Its helpers
`machine`, `run`, `tap` and `screen` make a new one short:

```rust
#[test]
fn utility_opens_its_menu() {
    let Some(mut m) = machine(false) else { return };
    run(&mut m, 4000);
    let before = screen(&m);
    tap(&mut m, front::UTILITY);
    assert_ne!(screen(&m), before);
}
```

## Finding a fault

1. **Repeat it.** The app logs each run's controls to `~/Library/Logs/TR-8S Emulator.log`. Do the last run over with
   `tr8s boot IMAGE MS --flash … --nor … --replay LOG`. Start the app with `--no-save` when hunting a fault, so
   that both runs begin with the same memory. For bad sound, see the log's `SOUND` lines: the time in
   milliseconds, the percentage of the samples that ran, and new gaps. There is one
   whenever these change, at most each second. Add `--live --pace` with that share, such as 0.5, to hear it again.
   A problem report from Help > Save Problem Report… works as `LOG` too, for its last run. It repeats exactly only with
   the same dumps, whose checksums are in its `RUN` line.
2. **See whether a processor stopped.** The app shows a message, and `tr8s boot` prints `stop` with the reason:
   an unknown instruction, a breakpoint (often the firmware's own failed check) or a jump to nowhere. `trail`
   shows how it got there.
3. **If it hangs,** look at `sampled`. One or two addresses with high counts are usually a loop waiting for a
   device. `tr8s boot --io` shows which registers were used, and from where.
4. **Look for that register** in `--io`. If it's listed, we have no model of it, and the loop is waiting for a
   bit that never changes. `idle dma` in the report is the same thing for a DMA transfer.
5. **Read core 1's own messages** in the app's inspector. The firmware prints errors there that never reach the LCD.

For sound, first compare `--wav` with `--wav … --no-jit`. If they differ, the translator is at fault. If they match,
narrow it down with `--dsp-log` for what the firmware asked, `--probe` for one value over time and `--dsp-trace` for
the instructions. The report also names overflows and transfers that aren't understood.

## Watching memory and trying single calls

The `probe` feature is for programs that take the firmware apart. It isn't in the app or in a normal `tr8s`, because it
slows every memory access and turns off the skipping of waits: then each instruction is seen, and takes its time.

```toml
tr8s-emu = { path = "../tr8s", features = ["probe"] }
```

| Hook | What it does |
| --- | --- |
| `bus.watch` | Counts or logs reads, writes and fetches in a range, with who made them. `run_traced` lets you look after each instruction |
| `probe::call` | Runs one function on a copy of a core, reports what it changed, and undoes it. Devices are read from a snapshot and never written; a call that needs one we can't copy stops and says so |
| `bus.stage_replay_at`, `probe::call_linked` | Put code of your own beside the firmware, and run it in place of a function |
| `bus.guide` | What you know of the program's task scheduler, as two functions. Without it, a call that switches tasks is refused |
| `diagnostic_quantum`, `priority_bits` | Change how the cores take turns, or how many priority bits they have, to see what depends on it |

What you know about one firmware, such as its addresses, belongs in your program and not here. That's what
`bus.guide` is for.

If a new device should work in single calls, add it to `probe/devices.rs` too. After changing anything a probe touches, run
`cargo test --release --features probe` as well as the usual tests.

## Adding a device

`io/timer.rs` is a complete device in about 50 lines and a good one to copy. A device has:

| Function | Purpose |
| --- | --- |
| `read(off)`, `write(off, v, now)` | Its registers |
| `poll(now)` | Do whatever is due by now |
| `next_event()` | When it next needs `poll`, or `u64::MAX` |
| `interrupt()` | Whether its interrupt line is on |

Then connect it in `io.rs`:

1. Add it to `Io` and `Io::new`.
2. Add its addresses to `read_word` and `write`. After a write that can change an interrupt, call `changed()`.
3. In `poll`, call its `poll` and pass `interrupt()` to `set_irq`.
4. In `poll`, add its `next_event()` to the minimum in `due`. If this is forgotten, the device works while a
   core is busy and stalls when both sleep, which is hard to spot.

If something outside the firmware changes a device, such as a card being inserted, call `Io::touch()` so that it's
looked at soon.

## Adding a control or an input

An input usually needs four pieces: a method on `Machine`, an `--at` action in `tr8s/src/main.rs`, a `Command` in the
app's `engine.rs`, and a line in the app's log. Write the log line in the same form as the `--at` action, because
that is how `--replay` reads it.

## Saying how we know

When a change models hardware, say at the code how it is known, in the words of [hardware.md](hardware.md): confirmed,
likely or a guess. If it comes from firmware other than v3.00, name the firmware and what it does that shows it, and keep
apart what it depends on and what we filled in. `COMMON` and `trade` in `tr8s/src/dsp/exec.rs` are an example. Then add or
change its row in hardware.md.

## Adding a processor instruction

`decode.rs` turns it into an `Insn` and `exec.rs` carries it out. `arm.rs` can be left alone: what its `known` doesn't list
goes to the interpreter. If you do translate it, mind `may_leave` and `sets`, which decide when flags may be dropped. Then run
`cargo test --release --lib arm::`, whose random instructions find mistakes that no firmware shows.

## Adding a DSP instruction

`dsp/decode.rs` turns program words into operations and `dsp/exec.rs` carries them out. Start there. `dsp/jit.rs` can
be left alone at first: it hands anything it can't translate to the interpreter. Then run
`translated_dsp_code_matches_the_interpreter`.

What an instruction does is often inferred from its effect. Add it, and how sure it is, to
[the list of those](hardware.md#instructions-that-the-tr-8s-needs-beyond-roland-plugout-reveng). Describe the instruction, and
don't quote a program that uses it.

## Pictures of the app

`--snap FILE.png` draws the window to a file without opening it or making a sound, and `--scene NAME` picks what to
show. This needs a debug build, so leave out `--release`:

```sh
cd tr8s-app
cargo run -- "$IMAGE" --flash "$FLASH" --snap panel.png
```

`--size 1080x703` sets the window's size, and `--window settings` with a `settings` scene shows that window. `SCENES` in
`main.rs` has the names.

Without `--snap` the app plays through the Mac's speakers.

## Giving it a new version

Set `version` in `tr8s-app/Cargo.toml` and `tr8s/Cargo.toml`, which stay the same, build both so that their `Cargo.lock`
follows, and add a section to [CHANGELOG.md](../CHANGELOG.md). Raise the middle number for something new to use, and the last
for fixes only. `make` in `tr8s-app` puts the version in the app and adds the build: how many commits there were, and the
last one. `+changes` after it means that some weren't committed. Under `cargo run` it says “development build” instead.
The sound device in `usb-device` has a version of its own, as it is installed apart from the app.

## Writing down what you find

- A fact about the hardware goes in the [hardware notes](hardware.md), marked **confirmed**, **likely** or **guess**, with a test
  that shows it if there is one.
- A change to what works goes in the [README's table](../README.md#what-runs-and-what-is-modelled), and a new option in
  [The `tr8s` command](command-line.md).
- No Roland code, data or keys go in this repository, and that includes test files, comments and program words. Run
  `./check-files.sh` before you commit: it looks for files that shouldn't be here.
