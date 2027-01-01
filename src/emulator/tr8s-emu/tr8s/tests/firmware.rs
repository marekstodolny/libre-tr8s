//! Runs v3.00 itself. Its files aren't in the repository: these tests look for your own in
//! `files/`, and say so when they are missing. docs/developing.md has their names.
use std::path::{Path, PathBuf};
use tr8s_emu::card::{Card, Shared};
use tr8s_emu::front;
use tr8s_emu::memory::{Memory, sum_of};
use tr8s_emu::io::{crc32, triggers::Pulse};
use tr8s_emu::machine::{Machine, V300_SHA256, flash_for};

const IMAGE: &str = "firmware.bin";
const FLASH: &str = "boot-flash.bin";
/// The first 11 MB or more of the sample flash.
const SAMPLES: &str = "sample-flash.bin";

fn local(name: &str) -> Option<Vec<u8>> {
    let found: Option<PathBuf> = Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().map(|d| d.join("files").join(name)).find(|p| p.exists());
    if found.is_none() {
        eprintln!("SKIPPED: files/{name} not found");
    }
    std::fs::read(found?).ok()
}

/// Only the start of the samples, so that some are missing.
fn few_samples() -> Option<Vec<u8>> {
    let mut samples = local(SAMPLES)?;
    samples.truncate(4 << 20);
    Some(samples)
}

/// A machine with the empty memory, or with the kits and patterns of a TR-8S.
fn machine(saved: bool) -> Option<Machine> {
    let image = local(IMAGE)?;
    let flash = if saved { Some(local(FLASH)?) } else { None };
    let m = Machine::new(&image, flash_for(&image, flash));
    assert_eq!(m.image_sha256, V300_SHA256);
    Some(m)
}

/// libre-tr8s's own diagnostic firmware, out of its update file: a tar of one App1 block.
fn usbdiag() -> Option<Machine> {
    let tar = local("usbdiag.bin")?;
    let image = tr8s_emu::firmware::image(tar).unwrap();
    Some(Machine::new(&image, flash_for(&image, None)))
}

fn screen(m: &Machine) -> String {
    m.bus.io.lcd.text().join("|")
}

#[track_caller]
fn run(m: &mut Machine, ms: u64) {
    m.run_ms(ms);
    assert_eq!(m.stopped(), None);
}

fn tap(m: &mut Machine, id: u8) {
    m.button(id, true);
    run(m, 50);
    m.button(id, false);
    run(m, 300);
}

#[test]
fn boots_to_the_version_then_reports_blank_memory() {
    let Some(image) = local(IMAGE) else { return };
    let mut m = Machine::new(&image, flash_for(&image, Some(vec![])));
    run(&mut m, 1000);
    assert_eq!(screen(&m), "     Roland     |     TR-8S      ");
    run(&mut m, 1000);
    assert_eq!(screen(&m), "                |        Ver.3.00");
    run(&mut m, 1200);
    assert!(screen(&m).starts_with("Sys Mem Damaged!"), "{}", screen(&m));
    tap(&mut m, front::ENTER);
    assert!(screen(&m).ends_with("PTN_001"), "{}", screen(&m));
}

#[test]
fn usbdiag_starts_and_waits_for_a_computer() {
    let Some(mut m) = usbdiag() else { return };
    run(&mut m, 150);
    assert_eq!(screen(&m), "   libre-tr8s   |usbdiag 0.6 cfw ");
    // It turns itself off if the power switch reads as off.
    run(&mut m, 2000);
    assert_eq!(screen(&m), "   libre-tr8s   |  usb wait...   ");
}

/// The bytes that came over USB since the last call, clock and active sensing aside.
fn usb_bytes(m: &mut Machine) -> Vec<u8> {
    m.take_usb().into_iter().flat_map(|(_, _, bytes)| bytes).filter(|b| ![0xf8, 0xfe].contains(b)).collect()
}

fn usb_reply(m: &mut Machine, message: &[u8]) -> Vec<u8> {
    m.usb_send(0, message);
    run(m, 20);
    usb_bytes(m)
}

#[test]
fn usbdiag_answers_over_usb() {
    let Some(mut m) = usbdiag() else { return };
    run(&mut m, 400);
    m.usb_plug(true);
    run(&mut m, 300);
    assert_eq!(screen(&m), "   libre-tr8s   |  usb-midi ok   ");
    let host = &m.bus.io.usb.host;
    let device = host.device().unwrap_or_else(|| panic!("{:?}", host.failure));
    assert_eq!((device.vendor, device.product), (0x1209, 1));
    assert_eq!((device.maker_name.as_str(), device.name.as_str()), ("libre-tr8s", "usbdiag 0.6"));

    let ping = [0xf0, 0x7d, 0, 0xf7];
    assert_eq!(usb_reply(&mut m, &ping), [0xf0, 0x7d, 0, 5, 0, 3, 0xf7]);
    // Version 5.03, configured at high speed, and a count of two frames in and one out.
    let status = usb_reply(&mut m, &[0xf0, 0x7d, 5, 0xf7]);
    let mut expected = vec![0xf0, 0x7d, 5, 0, 5, 0, 3, 0, 3];
    expected.extend([0; 14]);
    expected.extend([0, 0, 0, 2, 0, 0, 0, 1, 0, 0, 0, 0, 0xf7]);
    assert_eq!(status, expected);
    // PEEK: the 128 bytes at the start of its own image.
    let peek = usb_reply(&mut m, &[0xf0, 0x7d, 1, 6, 0, 0, 0, 0, 0, 0, 0, 0, 0, 8, 0, 0xf7]);
    let bytes: Vec<u8> = peek[3..peek.len() - 1].chunks(2).map(|n| n[0] << 4 | n[1]).collect();
    assert_eq!(bytes, m.bus.slice(0x6000_0000, 128));
    // NOR: sixteen bytes of the sample flash, which core 1 reads as memory, from an odd address.
    let sample: Vec<u8> = (0..64).map(|n| n * 3 + 1).collect();
    m.bus.io.nor.restore(0x29000, &sample);
    let nor = usb_reply(&mut m, &[0xf0, 0x7d, 0xd, 0, 0, 0, 2, 9, 0, 0, 1, 0, 0, 1, 0, 0xf7]);
    let bytes: Vec<u8> = nor[3..nor.len() - 1].chunks(2).map(|n| n[0] << 4 | n[1]).collect();
    assert_eq!((bytes[0], &bytes[1..]), (0, &sample[1..17]));
    // An unknown command is refused.
    assert_eq!(usb_reply(&mut m, &[0xf0, 0x7d, 0x70, 0xf7]), [0xf0, 0x7d, 0x7e, 0xf7]);

    // REATTACH drops off the bus and comes back.
    assert_eq!(usb_reply(&mut m, &[0xf0, 0x7d, 7, 0xf7]), [0xf0, 0x7d, 7, 0xf7]);
    run(&mut m, 60);
    assert_eq!(m.bus.io.usb.host.device(), None);
    run(&mut m, 500);
    assert_eq!(usb_reply(&mut m, &ping), [0xf0, 0x7d, 0, 5, 0, 3, 0xf7]);
}

#[test]
fn the_tr8s_carries_midi_over_usb() {
    let Some(mut m) = machine(true) else { return };
    m.usb_plug(true);
    run(&mut m, 4000);
    let host = &m.bus.io.usb.host;
    let device = host.device().unwrap_or_else(|| panic!("{:?}", host.failure));
    assert_eq!((device.vendor, device.product), (0x0582, 0x020a));
    assert_eq!((device.maker_name.as_str(), device.name.as_str()), ("Roland", "TR-8S"));

    // The clock runs all the time, 24 to a beat at 95 BPM.
    m.take_usb();
    run(&mut m, 1000);
    let clocks = m.take_usb().iter().filter(|e| e.2 == [0xf8]).count();
    assert!((37..=39).contains(&clocks), "{clocks} clocks");

    // An identity request gets Roland's number, and version 3.00.
    let identity = usb_reply(&mut m, &[0xf0, 0x7e, 0x7f, 6, 1, 0xf7]);
    assert_eq!(identity, [0xf0, 0x7e, 0x10, 6, 2, 0x41, 0x45, 3, 0, 0, 0, 3, 0, 0, 0xf7]);

    // So does the second cable, on that cable.
    let midi = m.bus.io.usb.host.device().unwrap().midi.unwrap();
    assert_eq!((midi.cables_to, midi.cables_from), (2, 2));
    m.usb_send(1, &[0xf0, 0x7e, 0x7f, 6, 1, 0xf7]);
    run(&mut m, 20);
    let second: Vec<u8> = m.take_usb().into_iter().filter(|e| e.1 == 1).flat_map(|e| e.2).collect();
    assert_eq!(second, identity);

    // Playing sends START and the drums' notes.
    tap(&mut m, front::START);
    let sent = usb_bytes(&mut m);
    assert!(sent.starts_with(&[0xfa, 0x99, 36]), "{sent:02x?}");
    tap(&mut m, front::START);

    // Pulled out it says nothing, and it is found again when plugged back in.
    m.usb_plug(false);
    m.take_usb();
    run(&mut m, 300);
    assert_eq!((m.take_usb().len(), m.bus.io.usb.host.device()), (0, None));
    m.usb_plug(true);
    run(&mut m, 400);
    assert_eq!(usb_reply(&mut m, &[0xf0, 0x7e, 0x7f, 6, 1, 0xf7]), identity);
}

#[test]
fn a_note_over_usb_plays_a_drum() {
    let Some(mut m) = machine(true) else { return };
    m.usb_plug(true);
    run(&mut m, 4000);
    m.bus.io.dsp.set_live(true);
    m.bus.io.dsp.audio.on = true;
    run(&mut m, 500);
    let loudest = |m: &mut Machine| {
        m.bus.io.dsp.audio.out.clear();
        run(m, 100);
        m.run_dsps();
        m.bus.io.dsp.audio.out.iter().fold(0f32, |p, s| p.max(s[0].abs()))
    };
    let quiet = loudest(&mut m);
    m.usb_send(0, &[0x99, 36, 100]);
    let bass_drum = loudest(&mut m);
    assert!(bass_drum > 0.005 && bass_drum > 10.0 * quiet, "{quiet} then {bass_drum}");
}

#[test]
fn choosing_usb_audio_starts_the_audio_bridge() {
    let Some(mut m) = machine(true) else { return };
    m.usb_plug(true);
    run(&mut m, 3500);
    let bridge = |m: &Machine| (m.bus.io.stored(0x4008_0900) >> 16, m.bus.io.stored(0x4008_0380) >> 2 & 1);
    assert_eq!(bridge(&m), (14, 0));
    assert!(m.bus.io.usb.host.device().is_some());
    // Interface 2 is audio to the computer. Its settings are off, 14 channels and 2.
    for (setting, expected) in [(2, (2, 1)), (1, (14, 1)), (0, (14, 0))] {
        m.bus.io.usb.host.choose(2, setting);
        m.bus.io.touch();
        run(&mut m, 5);
        assert_eq!(bridge(&m), expected, "setting {setting}");
        assert_eq!(m.bus.io.usb.host.failure, None);
    }
    m.bus.io.usb.host.choose(2, 3);
    m.bus.io.touch();
    run(&mut m, 5);
    assert!(m.bus.io.usb.host.failure.is_some());
}

/// Boots with a computer that has asked for `channels` of audio, the DSPs running.
fn usb_audio(channels: usize) -> Option<Machine> {
    let mut m = machine(true)?;
    m.bus.io.nor.data = local(SAMPLES)?;
    m.usb_plug(true);
    m.usb_audio(channels);
    run(&mut m, 4000);
    assert_eq!(m.bus.io.usb.host.failure, None);
    m.bus.io.dsp.set_live(true);
    m.bus.io.dsp.audio.on = true;
    m.bus.io.dsp.audio.usb.record = true;
    Some(m)
}

/// The peak of each channel in the next `ms`: what the computer receives, and what the jacks give.
fn usb_peaks(m: &mut Machine, ms: u64) -> ([f32; 14], [f32; 8]) {
    fn peaks<const N: usize>(samples: &mut Vec<[f32; N]>) -> [f32; N] {
        let peaks = std::array::from_fn(|ch| samples.iter().fold(0f32, |p, s| p.max(s[ch].abs())));
        samples.clear();
        peaks
    }
    m.run_dsps();
    m.bus.io.dsp.audio.usb.received.clear();
    m.bus.io.dsp.audio.out.clear();
    run(m, ms);
    m.run_dsps();
    let audio = &mut m.bus.io.dsp.audio;
    (peaks(&mut audio.usb.received), peaks(&mut audio.out))
}

/// Where DSP5 gets USB channels 3 to 14, from the words by which the firmware tells it.
fn usb_sources(m: &mut Machine) -> [u32; 12] {
    std::array::from_fn(|n| (f32::from_bits(m.bus.io.dsp.read(0x4112_82e8 + 4 * n as u32)) * 16384.0) as u32)
}

/// Gives each drum its own USB channel, in UTILITY.
fn separate_usb_channels(m: &mut Machine) {
    tap(m, front::UTILITY);
    find(m, "USB Audio");
    tap(m, front::ENTER);
    find(m, "INDIV");
    tap(m, front::ENTER);
    tap(m, front::UTILITY);
}

#[test]
fn each_drum_has_its_own_usb_channel() {
    let Some(mut m) = usb_audio(14) else { return };
    // As the dump has it, ASGN: the mix, and copies of the ASSIGN OUT jacks, to which nothing is routed.
    assert_eq!(usb_sources(&mut m), [181, 182, 183, 184, 185, 186, 0, 0, 0, 0, 0, 0]);
    m.usb_send(0, &[0x99, 36, 100]);
    let (usb, _) = usb_peaks(&mut m, 200);
    assert!(usb[0] > 0.005 && usb[2..].iter().all(|&p| p < 1e-6), "{usb:?}");
    separate_usb_channels(&mut m);
    assert_eq!(usb_sources(&mut m), std::array::from_fn(|n| 124 + n as u32));
    // A kit whose drums die away soon enough to tell apart.
    tap(&mut m, front::PTN_SELECT);
    tap(&mut m, front::STEP + 1);
    run(&mut m, 500);
    for (track, note) in [36, 38, 43, 47, 50, 37, 39, 42, 46, 49, 51].into_iter().enumerate() {
        let (before, _) = usb_peaks(&mut m, 20);
        m.usb_send(0, &[0x99, note, 127]);
        let (hit, _) = usb_peaks(&mut m, 100);
        let grown: Vec<usize> = (2..14).filter(|&ch| hit[ch] > 2.0 * before[ch] + 1e-3).collect();
        assert_eq!(grown, [track + 2], "note {note}: {before:?} then {hit:?}");
        run(&mut m, 900);
    }
    // The last one is EXT IN.
    let (before, _) = usb_peaks(&mut m, 20);
    m.play_ext_in(tones(), true);
    run(&mut m, 50);
    let (plugged, _) = usb_peaks(&mut m, 20);
    let grown: Vec<usize> = (2..14).filter(|&ch| plugged[ch] > 2.0 * before[ch] + 1e-3).collect();
    assert_eq!(grown, [13], "{before:?} then {plugged:?}");
    // The computer closes the stream, and nothing more comes.
    m.usb_audio(0);
    run(&mut m, 10);
    usb_peaks(&mut m, 1);
    run(&mut m, 20);
    m.run_dsps();
    assert!(m.bus.io.dsp.audio.usb.received.is_empty());
}

/// A filter in the snare of 2-15 once lost a step, grew without end and came out at 11, where a TR-8S gives 0.13.
#[test]
fn the_snare_of_2_15_is_not_too_loud() {
    let Some(mut m) = usb_audio(14) else { return };
    separate_usb_channels(&mut m);
    m.value(0x03, 255); // SD LEVEL
    m.value(front::K_VOLUME, 255);
    m.button(front::PTN_SELECT, true);
    run(&mut m, 100);
    tap(&mut m, front::STEP + 1);
    m.button(front::PTN_SELECT, false);
    run(&mut m, 100);
    tap(&mut m, front::STEP + 14);
    run(&mut m, 500);
    m.usb_send(0, &[0x99, 38, 127]);
    let (hit, _) = usb_peaks(&mut m, 300);
    assert!((0.05..1.0).contains(&hit[3]), "{hit:?}");
}

#[test]
fn separate_usb_channels_stay_after_write_and_switching_off() {
    let Some(mut m) = machine(true) else { return };
    let mut memory = Memory::new([0; 32], sum_of(local(FLASH).as_deref()));
    run(&mut m, 4000);
    assert!(m.usb_audio_is_assign());
    tap(&mut m, front::UTILITY);
    find(&mut m, "USB Audio");
    tap(&mut m, front::ENTER);
    find(&mut m, "INDIV");
    tap(&mut m, front::ENTER);
    assert!(!m.usb_audio_is_assign());
    memory.collect(&mut m);
    // Without WRITE it is lost, as other settings are.
    let mut unsaved = again(&memory);
    assert!(unsaved.usb_audio_is_assign());
    write(&mut m, "System");
    assert!(memory.collect(&mut m));
    let mut m = again(&memory);
    assert!(!m.usb_audio_is_assign());
    assert_eq!(usb_sources(&mut m), std::array::from_fn(|n| 124 + n as u32));
}

#[test]
fn what_the_computer_plays_comes_out_of_the_jacks() {
    for channels in [14, 2] {
        let Some(mut m) = usb_audio(channels) else { return };
        run(&mut m, 500);
        for ch in 0..8 {
            usb_peaks(&mut m, 30);
            let tone = |t: u32| 0.1 * (t as f32 * std::f32::consts::TAU / 96.0).sin();
            m.bus.io.dsp.audio.usb.play = (0..2880).map(|t| std::array::from_fn(|n| if n == ch { tone(t) } else { 0.0 })).collect();
            let (usb, jacks) = usb_peaks(&mut m, 30);
            // The first two go to MIX OUT, the rest to ASSIGN OUT 1 to 6. A stereo stream has only the first two.
            let loud: Vec<usize> = (0..8).filter(|&n| jacks[n] > 0.01).collect();
            assert_eq!(loud, if ch < 2 || channels == 14 { vec![ch] } else { vec![] }, "{channels} channels, {ch}: {jacks:?}");
            // None of it goes back to the computer.
            assert!(usb.iter().all(|&p| p < 0.002), "{channels} channels, {ch}: {usb:?}");
        }
    }
}

#[test]
fn both_cores_start_and_talk() {
    let Some(mut m) = machine(false) else { return };
    run(&mut m, 3000);
    let console = m.core1_console();
    assert!(console.iter().any(|l| l.contains("CORE1 DSP Ready")), "{console:?}");
    // The loader checks all seven DSPs, including DSPM's trailing halfword.
    assert!(!console.iter().any(|l| l.contains("VerifyProg() = NG")), "{console:?}");
    let image = m.bus.peek32(0x2008_0038 + 6 * 12);
    let section = m.bus.peek32(image + 4);
    assert_eq!(m.bus.peek32(section + 4), 34);
    let source = m.bus.peek32(section + 12);
    assert_eq!(m.bus.io.dsp.read(0x4126_0020) >> 16, m.bus.peek32(source + 32) >> 16);
    assert_eq!(m.bus.io.dsp.dspm, IDLE);
    // Interrupt 6 is each core's doorbell for the other.
    assert!(m.cpu.iter().all(|c| c.taken[16 + 6] > 0));
}

#[test]
fn buttons_and_dials_change_the_screen() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 3500);
    assert!(screen(&m).starts_with("TR-REC:"), "{}", screen(&m));
    assert!(screen(&m).ends_with("Sakura"), "{}", screen(&m));
    tap(&mut m, front::KIT);
    let kit = screen(&m);
    assert!(kit.starts_with("KIT:"), "{kit}");
    m.encoder(0, 1);
    run(&mut m, 300);
    assert!(screen(&m).starts_with("KIT:") && screen(&m) != kit, "{}", screen(&m));
    m.value(front::LANES[0][2], 200);
    run(&mut m, 100);
    assert_eq!(screen(&m), "INST:BD         |Decay        200");
}

#[test]
fn playing_moves_the_step_lights_and_sends_midi() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4000);
    m.take_midi();
    let start = front::button_led(front::START).unwrap();
    let before = m.light(start);
    m.button(front::START, true);
    // One bar takes 2.53 seconds.
    let mut dark = [false; 16];
    for ms in 0..2700 {
        run(&mut m, 1);
        if ms == 50 {
            m.button(front::START, false);
        }
        for (n, seen) in dark.iter_mut().enumerate() {
            *seen |= m.light(front::step_led(n)) == [0; 3];
        }
    }
    assert_ne!(m.light(start), before);
    assert_eq!(dark, [true; 16], "the running light should pass every step");
    let midi = m.take_midi();
    let count = |b: u8| midi.iter().filter(|m| m.1 == b).count();
    assert_eq!(count(0xfa), 1);
    // 95 beats a minute at 24 clocks a beat is one every 26.3 ms.
    assert!((101..=104).contains(&count(0xf8)), "{} clocks", count(0xf8));
    assert!(count(0x99) > 5, "{} notes", count(0x99));
}

#[test]
fn midi_in_sets_the_tempo_and_starts_and_stops() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4000);
    m.midi_clock(140.0);
    run(&mut m, 500);
    // START blinks while stopped, so go by the screen: the mark after TR-REC changes.
    let stopped = m.bus.io.lcd.row(0);
    m.take_midi();
    m.midi_in(&[0xfa]);
    // A bar at 140 is 1714 ms; at the pattern's own 95 it is 2526.
    let mut dark = [false; 16];
    for _ in 0..1750 {
        run(&mut m, 1);
        for (n, seen) in dark.iter_mut().enumerate() {
            *seen |= m.light(front::step_led(n)) == [0; 3];
        }
    }
    assert_ne!(m.bus.io.lcd.row(0), stopped);
    assert_eq!(dark, [true; 16], "the running light should pass every step");
    // It passes the clocks on: 1750 ms at 17.86 ms each.
    let sent = m.take_midi();
    let count = |b: u8| sent.iter().filter(|m| m.1 == b).count();
    assert!((97..=99).contains(&count(0xf8)), "{} clocks", count(0xf8));
    assert!(count(0x99) > 5, "{} notes", count(0x99));
    m.midi_in(&[0xfc]);
    run(&mut m, 200);
    assert_eq!(m.bus.io.lcd.row(0), stopped);
    m.take_midi();
    run(&mut m, 1000);
    assert!(m.take_midi().iter().all(|m| m.1 >= 0xf8), "notes after Stop");
}

#[test]
fn midi_in_changes_pattern_and_kit_once_allowed() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4000);
    let pattern = |m: &mut Machine| {
        run(m, 400);
        m.bus.io.lcd.text()[1].trim().to_string()
    };
    // Program 2 on channel 10, the pattern channel. The saved settings turn Rx Prog Chg off.
    m.midi_in(&[0xc9, 1]);
    assert_eq!(pattern(&mut m), "Sakura");
    tap(&mut m, front::UTILITY);
    for _ in 0..60 {
        if screen(&m).contains("Rx Prog Chg") {
            break;
        }
        m.encoder(0, 1);
        run(&mut m, 60);
    }
    assert!(screen(&m).ends_with("Rx Prog Chg OFF"), "{}", screen(&m));
    tap(&mut m, front::ENTER);
    m.encoder(0, 1);
    run(&mut m, 300);
    assert!(screen(&m).ends_with("ON"), "{}", screen(&m));
    tap(&mut m, front::UTILITY);
    assert_eq!(pattern(&mut m), "Sakura");
    m.midi_in(&[0xc9, 1]);
    assert_eq!(pattern(&mut m), "SOHOuse");
    // Kits go by channel 1.
    tap(&mut m, front::KIT);
    let kit = screen(&m);
    m.midi_in(&[0xc0, 41]);
    run(&mut m, 400);
    let first = screen(&m);
    assert!(first.starts_with("KIT:") && first != kit, "{kit} still");
    m.midi_in(&[0xc0, 42]);
    run(&mut m, 400);
    let second = screen(&m);
    assert_ne!(first, second);
    // The next program is the next kit.
    m.encoder(0, -1);
    run(&mut m, 400);
    assert_eq!(screen(&m), first);
}

#[test]
fn a_slider_picks_its_own_colour_in_the_kit_settings() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 3500);
    m.button(front::SHIFT, true);
    run(&mut m, 50);
    tap(&mut m, front::KIT);
    m.button(front::SHIFT, false);
    for _ in 0..160 {
        if screen(&m).contains("KIT:COLOR") {
            break;
        }
        m.encoder(0, 1);
        run(&mut m, 60);
    }
    assert!(screen(&m).contains("BD       PURPLE"), "{}", screen(&m));
    let fader = |m: &Machine, track| front::fader_leds(track).map(|l| m.light(l).map(|v| v > 0));
    tap(&mut m, front::ENTER);
    for (slider, name, lit) in [(0, "RED", [true, false, false]), (60, "YELLOW", [true, true, false]), (255, "WHITE", [true; 3])] {
        m.value(front::LANES[0][0], slider);
        run(&mut m, 250);
        assert!(screen(&m).ends_with(name), "{}", screen(&m));
        assert_eq!(fader(&m, 0), [lit; 2]);
    }
}

/// Turns VALUE until the screen shows `want`.
#[track_caller]
fn find(m: &mut Machine, want: &str) {
    for _ in 0..200 {
        if screen(m).contains(want) {
            return;
        }
        m.encoder(0, 1);
        run(m, 100);
    }
    panic!("no {want}: {}", screen(m));
}

/// Opens UTILITY with a card in the slot, which is when the firmware powers it.
fn utility(card: &Shared, item: &str) -> Option<Machine> {
    let mut m = machine(true)?;
    m.insert_card(Some(card.clone()));
    run(&mut m, 3500);
    tap(&mut m, front::UTILITY);
    find(&mut m, item);
    run(&mut m, 1500);
    Some(m)
}

/// Presses ENTER, past a name or a list of one file, until the firmware asks whether to go on.
#[track_caller]
fn ask(m: &mut Machine) {
    for _ in 0..4 {
        tap(m, front::ENTER);
        run(m, 500);
        if screen(m).contains("[OK]") {
            return;
        }
    }
    panic!("no question: {}", screen(m));
}

/// Answers OK to the question on screen, and waits until the firmware says it is done.
#[track_caller]
fn confirm(m: &mut Machine, longest: u64) {
    assert!(screen(m).contains("[Cancel] [OK]"), "{}", screen(m));
    m.encoder(0, 1);
    run(m, 100);
    m.button(front::ENTER, true);
    run(m, 50);
    m.button(front::ENTER, false);
    let mut seen = String::new();
    for _ in 0..longest / 50 {
        run(m, 50);
        seen = screen(m);
        if seen.contains("Completed") {
            return;
        }
        assert!(!seen.contains("Err"), "{seen}");
    }
    panic!("not done: {seen}");
}

/// Just enough of FAT16 to look at a card the firmware formatted, and to put a file on it.
struct Fat {
    card: Shared,
    fat: u32,
    fat_blocks: u32,
    root: u32,
    data: u32,
    cluster: u32,
}

impl Fat {
    fn new(card: &Shared) -> Fat {
        let block = |n| card.lock().unwrap().read(n);
        let half = |b: &[u8], at: usize| u16::from_le_bytes([b[at], b[at + 1]]) as u32;
        let start = u32::from_le_bytes(block(0)[454..458].try_into().unwrap());
        let b = block(start);
        assert_eq!((half(&b, 510), &b[54..59]), (0xaa55, &b"FAT16"[..]));
        let (fat, fat_blocks) = (start + half(&b, 14), half(&b, 22));
        let root = fat + b[16] as u32 * fat_blocks;
        Fat { card: card.clone(), fat, fat_blocks, root, data: root + half(&b, 17) / 16, cluster: b[13] as u32 }
    }

    /// Blocks of a directory: the root, or the one cluster a new one has.
    fn blocks(&self, dir: u32) -> std::ops::Range<u32> {
        if dir == 0 { self.root..self.data } else { self.at(dir)..self.at(dir + 1) }
    }

    fn at(&self, cluster: u32) -> u32 {
        self.data + (cluster - 2) * self.cluster
    }

    /// First cluster and size of a file or directory.
    fn find(&self, path: &str) -> Option<(u32, u32)> {
        let mut found = (0, 0);
        for part in path.split('/') {
            let (stem, end) = part.split_once('.').unwrap_or((part, ""));
            let name = format!("{stem:<8}{end:<3}");
            let entries: Vec<u8> = self.blocks(found.0).flat_map(|n| self.card.lock().unwrap().read(n)).collect();
            let e = entries.chunks(32).find(|e| &e[..11] == name.as_bytes())?;
            found = (u16::from_le_bytes([e[26], e[27]]) as u32, u32::from_le_bytes(e[28..32].try_into().unwrap()));
        }
        Some(found)
    }

    fn read(&self, path: &str) -> Vec<u8> {
        let (mut cluster, size) = self.find(path).unwrap_or_else(|| panic!("no {path}"));
        let mut card = self.card.lock().unwrap();
        let mut bytes = vec![];
        while bytes.len() < size as usize {
            bytes.extend((self.at(cluster)..self.at(cluster + 1)).flat_map(|n| card.read(n)));
            let entry = 2 * (cluster as usize % 256);
            cluster = u16::from_le_bytes(card.read(self.fat + cluster / 256)[entry..entry + 2].try_into().unwrap()) as u32;
        }
        bytes.truncate(size as usize);
        bytes
    }

    /// Puts a file of up to 256 clusters where the first copy of the table has a free block of entries.
    fn add(&self, dir: &str, name: &[u8; 11], bytes: &[u8]) {
        let mut card = self.card.lock().unwrap();
        let free = (0..self.fat_blocks).find(|&n| card.read(self.fat + n).iter().all(|&b| b == 0)).unwrap();
        let (first, count) = (free * 256, bytes.len().div_ceil(self.cluster as usize * 512));
        assert!(count <= 256);
        let mut table = [0; 512];
        for i in 0..count {
            let next = if i + 1 < count { first as u16 + i as u16 + 1 } else { 0xffff };
            table[2 * i..2 * i + 2].copy_from_slice(&next.to_le_bytes());
        }
        for at in [self.fat, self.fat + self.fat_blocks] {
            card.write(at + free, table);
        }
        for (i, part) in bytes.chunks(512).enumerate() {
            let mut b = [0; 512];
            b[..part.len()].copy_from_slice(part);
            card.write(self.at(first) + i as u32, b);
        }
        drop(card);
        let at = self.blocks(self.find(dir).unwrap().0).start;
        let mut card = self.card.lock().unwrap();
        let mut b = card.read(at);
        let e = b.chunks_mut(32).find(|e| e[0] == 0).unwrap();
        e[..11].copy_from_slice(name);
        e[11] = 0x20;
        e[26..28].copy_from_slice(&(first as u16).to_le_bytes());
        e[28..32].copy_from_slice(&(bytes.len() as u32).to_le_bytes());
        card.write(at, b);
    }
}

/// A card formatted by the firmware.
fn formatted() -> Option<Shared> {
    let card = Card::blank(128 << 20).unwrap().share();
    let mut m = utility(&card, "Format ")?;
    tap(&mut m, front::ENTER);
    confirm(&mut m, 5000);
    // It must have been written by the time the firmware says so.
    m.insert_card(None);
    assert_eq!(m.bus.io.sd.unknown, []);
    Some(card)
}

#[test]
fn a_card_can_be_formatted_and_a_sample_imported_from_it() {
    let Some(card) = formatted() else { return };
    let fat = Fat::new(&card);
    for dir in ["BACKUP", "SAMPLE", "EXPORT/KIT", "EXPORT/PATTERN"] {
        assert!(fat.find(&format!("ROLAND/TR-8S/{dir}")).is_some(), "no {dir}");
    }

    // Half a second at 44.1 kHz, 16 bits, mono, that is like nothing in the dump.
    let sound: Vec<u8> = (0..22050i32).flat_map(|n| (((n * 7919) % 20011 - 10005) as i16).to_le_bytes()).collect();
    let mut wav = b"RIFF".to_vec();
    wav.extend((36 + sound.len() as u32).to_le_bytes());
    wav.extend(b"WAVEfmt \x10\0\0\0\x01\0\x01\0");
    wav.extend(44100u32.to_le_bytes());
    wav.extend(88200u32.to_le_bytes());
    wav.extend(b"\x02\0\x10\0data");
    wav.extend((sound.len() as u32).to_le_bytes());
    wav.extend(&sound);
    fat.add("ROLAND/TR-8S/SAMPLE", b"TEST    WAV", &wav);

    let mut m = utility(&card, "Import ").unwrap();
    tap(&mut m, front::ENTER);
    run(&mut m, 700);
    tap(&mut m, front::ENTER);
    run(&mut m, 700);
    assert!(screen(&m).contains("TEST.WAV"), "{}", screen(&m));
    tap(&mut m, front::ENTER);
    confirm(&mut m, 5000);
    let (store, probe) = (&m.bus.io.nor.data, &sound[4000..4064]);
    let at = store.windows(probe.len()).position(|w| w == probe).expect("the sound in the sample flash");
    println!("the sound is at {:x}", at - 4000);
    assert!(store[at - 4000..].starts_with(&sound));
    // Where docs/memory-formats.md says: the first place for the user's samples, and records 624 of the two lists.
    let flash = &m.bus.io.qspi.flash.data;
    assert_eq!(at - 4000, 0xd0_0000);
    assert_eq!(&flash[0xd3_0020 + 624 * 0x24..][..0x12], b"TEST\0\0\0\0\0\0\0\0\0\0\0\0\0\x02");
    let words: Vec<u32> = flash[0xd4_0020 + 624 * 0x40..][..0x20].chunks(4).map(|b| u32::from_le_bytes(b.try_into().unwrap())).collect();
    assert_eq!(words, [0xd0_0000, 0xd0_0000, 44100, 0, 22049, 22049, 44100, 0x1201]);

    // It is kept, and so is the firmware's list with it.
    let mut memory = Memory::new([0; 32], [0; 32]);
    assert!(memory.collect(&mut m));
    let mut m = again(&memory);
    assert!(m.bus.io.nor.data[at - 4000..].starts_with(&sound));
    tap(&mut m, front::SAMPLE);
    run(&mut m, 500);
    println!("{}", screen(&m));
}

/// The firmware's debug menu writes every kit to the card as text, a column for each setting. In these kits each byte is
/// 0 or 1: kit `n` holds bit `n` of the byte's own offset, so the numbers down a column say where the setting is.
#[test]
fn kit_settings_are_where_the_page_says() {
    let Some(card) = formatted() else { return };
    let mut m = machine(false).unwrap();
    let store = &mut m.bus.io.qspi.flash.data[0xd0_0000..][..0x20 + 128 * 0x520];
    for (kit, record) in store[0x20..].chunks_mut(0x520).take(11).enumerate() {
        for (at, byte) in record.iter_mut().enumerate().skip(0x10) {
            *byte = (at >> kit & 1) as u8;
        }
    }
    let sum = crc32(&store[0x20..]);
    store[0x10..0x14].copy_from_slice(&sum.to_le_bytes());
    let sum = crc32(&store[4..0x20]);
    store[..4].copy_from_slice(&sum.to_le_bytes());

    m.insert_card(Some(card.clone()));
    run(&mut m, 3500);
    tap(&mut m, front::UTILITY);
    find(&mut m, "Version ");
    tap(&mut m, front::ENTER);
    run(&mut m, 500);
    let pad = |n: u8| front::STEP + n - 1;
    m.button(front::SHIFT, true);
    run(&mut m, 200);
    for n in [1, 10, 10, 4] {
        tap(&mut m, pad(n));
        run(&mut m, 100);
    }
    m.button(front::SHIFT, false);
    run(&mut m, 2500);
    m.button(front::SHIFT, true);
    run(&mut m, 100);
    m.button(pad(1), true);
    run(&mut m, 100);
    tap(&mut m, front::ENTER);
    m.button(pad(1), false);
    m.button(front::SHIFT, false);
    run(&mut m, 500);
    assert!(screen(&m).contains("DEBUG MENU"), "{}", screen(&m));
    tap(&mut m, front::ENTER);
    run(&mut m, 500);
    find(&mut m, "KIT");
    ask(&mut m);
    confirm(&mut m, 20_000);

    let text = Fat::new(&card).read("ROLAND/TR-8S/DUMP/KIT/TR8S_KIT.TSV");
    let text = String::from_utf8_lossy(&text);
    let rows: Vec<Vec<&str>> = text.lines().take(12).map(|l| l.split('\t').collect()).collect();
    // `ON (1)`, `1` or, for settings of more bytes, one number for all of them. The lowest byte is what counts.
    let bit = |cell: &str| {
        let number = cell.rsplit('(').next().unwrap().trim_end_matches(')');
        number.parse::<u32>().map(|n| n as usize & 1)
    };
    let at = |name: &str| {
        let column = rows[0].iter().position(|c| *c == name).unwrap_or_else(|| panic!("no {name}"));
        (0..11).map(|kit| bit(rows[kit + 1][column]).unwrap_or_else(|_| panic!("{name}: {}", rows[kit + 1][column])) << kit).sum::<usize>()
    };
    for (name, offset) in [
        ("CMN:Level", 0x10),
        ("CMN:Group(Master)", 0x11),
        ("CMN:Group(Slave)", 0x12),
        ("CMN:INST GROUP(BD)", 0x14),
        ("CMN:BD", 0x2a),
        ("REV:Type", 0x44),
        ("REV:Density", 0x4a),
        ("DLY:Type", 0x6c),
        ("DLY:Reverb Send", 0x80),
        ("MFX:Type", 0xa0),
        ("MFX:Sw", 0xa1),
        ("MFX:Ctrl", 0xb4),
        ("MFX:PRM23", 0xcc),
        ("EXT_IN:SideChnSrc", 0xd0),
        ("EXT_IN:DelaySend", 0xd6),
        ("LFO:Waveform", 0xf8),
        ("LFO:Tempo Sync", 0xfa),
        ("CTRL:Sel", 0x11c),
        ("CTRL:User1", 0x11d),
        ("CTRL:User4", 0x13e),
        ("OUT:BD", 0x16c),
        ("OUT:EXT IN", 0x177),
        ("REF:BD", 0x178),
        ("REF:RC", 0x182),
        ("INST_01:Tune", 0x186),
        ("INST_01:CATEGORY LOCK", 0x190),
        ("INST_01:PARAM00", 0x1a0),
        ("INST_11:PARAM23", 0x3bf),
        ("INST_FX_01:Type", 0x3c0),
        ("INST_FX_01:PRM00", 0x3c5),
        ("INST_FX_11:PRM23", 0x51c),
    ] {
        assert_eq!(at(name), offset, "{name}: {:x}", at(name));
    }
}

/// The machine switched off and on again, with only `memory` kept.
fn again(memory: &Memory) -> Machine {
    let image = local(IMAGE).unwrap();
    // By way of a file, as it would be.
    let path = std::env::temp_dir().join(format!("tr8s-again-{}-{:?}.tr8smem", std::process::id(), std::thread::current().id()));
    memory.write(&path).unwrap();
    let memory = Memory::read(&std::fs::read(&path).unwrap()).unwrap();
    std::fs::remove_file(&path).unwrap();
    let mut m = Machine::new(&image, flash_for(&image, Some(memory.boot_flash(local(FLASH)))));
    memory.put_samples(&mut m.bus.io.nor);
    run(&mut m, 4000);
    m
}

/// Presses WRITE, picks `what`, and answers every question with OK.
#[track_caller]
fn write(m: &mut Machine, what: &str) {
    tap(m, front::WRITE);
    find(m, what);
    for _ in 0..4 {
        tap(m, front::ENTER);
        if screen(m).contains("Completed!") {
            run(m, 2000);
            return;
        }
    }
    panic!("not written: {}", screen(m));
}

fn steps(m: &Machine) -> Vec<bool> {
    (0..16).map(|n| m.light(front::step_led(n)) != [0; 3]).collect()
}

#[test]
fn what_write_stores_is_there_after_switching_off() {
    let Some(mut m) = machine(true) else { return };
    let mut memory = Memory::new([0; 32], sum_of(local(FLASH).as_deref()));
    run(&mut m, 4000);
    assert!(!memory.collect(&mut m), "starting writes nothing");
    // A pattern: turn step 2 of the bass drum over.
    tap(&mut m, front::TRACK);
    let before = steps(&m);
    tap(&mut m, front::STEP + 1);
    run(&mut m, 500);
    let edited = steps(&m);
    assert_ne!(before, edited);
    assert!(!memory.collect(&mut m), "nothing is stored before WRITE");
    write(&mut m, "Pattern");
    assert!(memory.collect(&mut m));
    let mut m = again(&memory);
    tap(&mut m, front::TRACK);
    assert_eq!(steps(&m), edited);
    // On top of that, a setting: LCD contrast from 5 to 7.
    tap(&mut m, front::UTILITY);
    assert!(screen(&m).ends_with(" 5"), "{}", screen(&m));
    tap(&mut m, front::ENTER);
    m.encoder(0, 2);
    run(&mut m, 200);
    write(&mut m, "System");
    assert!(memory.collect(&mut m));
    // And a kit: its level. SHIFT with KIT edits it.
    tap(&mut m, front::UTILITY);
    let kit = |m: &mut Machine| {
        m.button(front::SHIFT, true);
        run(m, 50);
        tap(m, front::KIT);
        m.button(front::SHIFT, false);
        run(m, 300);
    };
    kit(&mut m);
    let level = screen(&m);
    assert!(level.contains("Level"), "{level}");
    tap(&mut m, front::ENTER);
    m.encoder(0, 5);
    run(&mut m, 200);
    tap(&mut m, front::ENTER);
    let louder = screen(&m);
    assert_ne!(level, louder);
    write(&mut m, "Kit");
    assert!(memory.collect(&mut m));

    let mut m = again(&memory);
    tap(&mut m, front::TRACK);
    assert_eq!(steps(&m), edited);
    kit(&mut m);
    assert_eq!(screen(&m), louder);
    tap(&mut m, front::KIT);
    tap(&mut m, front::UTILITY);
    assert!(screen(&m).ends_with(" 7"), "{}", screen(&m));
    // The dump is as it was.
    let mut m = machine(true).unwrap();
    run(&mut m, 4000);
    tap(&mut m, front::TRACK);
    assert_eq!(steps(&m), before);
}

/// Taps the first step of an empty bass drum track on, plays, and returns the loudest the master output gets.
fn bass_on_step_one(m: &mut Machine) -> f32 {
    tap(m, front::TR_REC);
    tap(m, front::TRACK);
    // Only the marks on the beats, which are dim.
    assert!((0..16).all(|n| m.light(front::step_led(n)).iter().all(|&l| l < 64)));
    tap(m, front::STEP);
    m.bus.io.dsp.audio.on = true;
    run(m, 300);
    m.bus.io.dsp.audio.out.clear();
    tap(m, front::START);
    run(m, 1000);
    m.bus.io.dsp.audio.out.iter().fold(0.0, |p, s| p.max(s[0].abs()))
}

#[test]
fn the_empty_memory_starts_without_a_complaint_and_plays() {
    let Some(mut m) = machine(false) else { return };
    let mut seen = vec![];
    for _ in 0..40 {
        run(&mut m, 100);
        seen.push(screen(&m));
    }
    assert!(!seen.iter().any(|s| s.contains("Damaged")), "{seen:?}");
    assert!(screen(&m).ends_with("PTN_001"), "{}", screen(&m));
    let peak = bass_on_step_one(&mut m);
    assert!((0.01..1.0).contains(&peak), "{peak}");
}

#[test]
fn every_track_of_the_empty_memory_has_a_sound_without_samples() {
    let Some(mut m) = machine(false) else { return };
    m.bus.io.dsp.audio.on = true;
    run(&mut m, 4500);
    for (track, note) in [36, 38, 43, 47, 50, 37, 39, 42, 46, 49, 51].into_iter().enumerate() {
        m.bus.io.dsp.audio.out.clear();
        m.midi_in(&[0x99, note, 100]);
        run(&mut m, 250);
        let peak = m.bus.io.dsp.audio.out.iter().fold(0f32, |p, s| p.max(s[0].abs()));
        println!("{} {peak}", front::TRACKS[track]);
        assert!((0.003..1.0).contains(&peak), "{} {peak}", front::TRACKS[track]);
        run(&mut m, 1500);
    }
}

#[test]
fn what_is_stored_in_the_empty_memory_stays() {
    let Some(mut m) = machine(false) else { return };
    let mut memory = Memory::new([0; 32], sum_of(None));
    run(&mut m, 4000);
    tap(&mut m, front::TR_REC);
    tap(&mut m, front::TRACK);
    tap(&mut m, front::STEP + 1);
    run(&mut m, 500);
    let edited = steps(&m);
    assert!(edited[1]);
    write(&mut m, "Pattern");
    assert!(memory.collect(&mut m));
    let image = local(IMAGE).unwrap();
    let mut m = Machine::new(&image, flash_for(&image, Some(memory.boot_flash(None))));
    run(&mut m, 4000);
    assert!(screen(&m).ends_with("PTN_001"), "{}", screen(&m));
    tap(&mut m, front::TR_REC);
    tap(&mut m, front::TRACK);
    assert_eq!(steps(&m), edited);
}

#[test]
fn a_card_can_come_and_go_and_be_locked() {
    let Some(card) = formatted() else { return };
    // What is seen after ENTER, and after another.
    let import = |m: &mut Machine| {
        let mut seen = vec![];
        for _ in 0..2 {
            m.button(front::ENTER, true);
            run(m, 50);
            m.button(front::ENTER, false);
            for _ in 0..12 {
                run(m, 50);
                seen.push(screen(m));
            }
        }
        seen.dedup();
        seen
    };
    let mut m = utility(&card, "Import ").unwrap();
    let says = |m: &mut Machine, want: &str| {
        let seen = import(m);
        assert!(seen.iter().any(|s| s.contains(want)), "{seen:?}");
    };
    says(&mut m, "Not Found!");
    let mut m = utility(&card, "Import ").unwrap();
    m.insert_card(None);
    run(&mut m, 1000);
    says(&mut m, "SDCard NotReady!");
    m.insert_card(Some(card.clone()));
    run(&mut m, 2000);
    // ENTER leaves the message first.
    tap(&mut m, front::ENTER);
    says(&mut m, "Not Found!");

    card.lock().unwrap().locked = true;
    let mut m = utility(&card, "Format ").unwrap();
    tap(&mut m, front::ENTER);
    m.encoder(0, 1);
    run(&mut m, 100);
    says(&mut m, "Write Protected!");
    assert_eq!(m.bus.io.sd.blocks_written, 0);
}

/// All of the user's memory to a card and back, which takes a TR-8S over a minute.
#[test]
#[ignore = "takes minutes: cargo test --release backup -- --ignored"]
fn a_backup_can_be_restored() {
    let Some(card) = formatted() else { return };
    let Some(nor) = local(SAMPLES) else { return };
    let user = 0xd0_0000..0xe0_0000;
    // The dump ends before the user's samples, so make some up.
    let mut samples = nor.clone();
    samples.resize(user.end, 0xff);
    samples[user.clone()].iter_mut().enumerate().for_each(|(n, b)| *b = (n * 7919 >> 5) as u8);
    let mut m = utility(&card, "Backup ").unwrap();
    m.bus.io.nor.data = samples.clone();
    let was = m.bus.io.qspi.flash.data.clone();
    ask(&mut m);
    confirm(&mut m, 90_000);
    let (_, size) = Fat::new(&card).find("ROLAND/TR-8S/BACKUP/TR8S_BAK.BIN").expect("a backup");
    assert!(size > 50_000_000, "{size}");
    // Onto a machine that has other samples, and none of the kits and patterns.
    let mut m = utility(&card, "Restore ").unwrap();
    m.bus.io.nor.data = nor;
    let spoilt = 0xa0_0000..0xd0_0000;
    m.bus.io.qspi.flash.data[spoilt.clone()].fill(0xff);
    ask(&mut m);
    confirm(&mut m, 90_000);
    // The first area starts with what look like its checksum and a count of how often it was stored.
    m.bus.io.qspi.flash.data[0xa0_0000..0xa0_0005].copy_from_slice(&was[0xa0_0000..0xa0_0005]);
    let differ = |now: &[u8], was: &[u8], range: std::ops::Range<usize>| {
        range.step_by(0x1000).filter(|&a| now.get(a..a + 0x1000) != was.get(a..a + 0x1000)).map(|a| format!("{a:x}")).collect::<Vec<_>>()
    };
    let sectors = differ(&m.bus.io.qspi.flash.data, &was, spoilt);
    let samples = differ(&m.bus.io.nor.data, &samples, user);
    assert!(samples.is_empty(), "samples differ: {samples:?}");
    assert!(sectors.is_empty(), "kits and patterns differ: {sectors:?}");
}

/// Milliseconds from the first pulse on a jack to each, and every length, both rounded.
fn pulses(m: &Machine, all: &[Pulse], jack: usize) -> (Vec<u64>, Vec<u64>) {
    let ms = |cycles: u64| (cycles + m.hz() / 2000) / (m.hz() / 1000);
    let mine: Vec<_> = all.iter().filter(|p| p.jack == jack).collect();
    (mine.iter().map(|p| ms(p.start - mine[0].start)).collect(), mine.iter().map(|p| ms(p.length)).collect())
}

#[test]
fn trigger_out_follows_its_track() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4000);
    // CC and RC together show the trigger track. Pattern 1-01 has it on every step; take four out.
    m.button(front::TRACK + 9, true);
    run(&mut m, 100);
    tap(&mut m, front::TRACK + 10);
    m.button(front::TRACK + 9, false);
    run(&mut m, 300);
    for step in [2, 3, 4, 8] {
        tap(&mut m, front::STEP + step - 1);
    }
    assert_eq!(m.take_triggers(), []);
    m.button(front::START, true);
    run(&mut m, 60);
    m.button(front::START, false);
    // 16 steps take 2526 ms at 95 BPM, and the first comes 10 to 16 ms after START.
    run(&mut m, 2460);
    let all = m.take_triggers();
    let (at, lengths) = pulses(&m, &all, 0);
    let steps: Vec<_> = at.iter().map(|t| (*t as f64 / 157.89).round() as u64 + 1).collect();
    assert_eq!(steps, [1, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 16]);
    assert!(at.iter().zip(&steps).all(|(t, s)| (*t as f64 - (*s - 1) as f64 * 157.89).abs() < 1.5), "{at:?}");
    assert!(lengths.iter().all(|l| (5..=7).contains(l)), "{lengths:?}");
    assert_eq!(all.len(), at.len(), "a jack that isn't set to TRIGGER");
}

#[test]
fn an_assign_out_set_to_trigger_pulses_with_its_drum() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4000);
    tap(&mut m, front::UTILITY);
    find(&mut m, "ASSIGN OUT 4:");
    tap(&mut m, front::ENTER);
    find(&mut m, "TRIGGER");
    tap(&mut m, front::ENTER);
    tap(&mut m, front::UTILITY);
    m.button(front::SHIFT, true);
    run(&mut m, 50);
    tap(&mut m, front::KIT);
    m.button(front::SHIFT, false);
    find(&mut m, "KIT:OUTPUT");
    assert!(screen(&m).contains("BD"), "{}", screen(&m));
    tap(&mut m, front::ENTER);
    find(&mut m, "ASSIGN 4");
    tap(&mut m, front::ENTER);
    tap(&mut m, front::KIT);
    m.bus.io.dsp.audio.on = true;
    m.usb_plug(true);
    m.usb_audio(14);
    run(&mut m, 500);
    m.run_dsps();
    m.bus.io.dsp.audio.out.clear();
    m.bus.io.dsp.audio.usb.record = true;
    m.take_triggers();
    m.button(front::START, true);
    run(&mut m, 60);
    m.button(front::START, false);
    run(&mut m, 2460);
    m.run_dsps();
    let all = m.take_triggers();
    // USB Audio at ASGN sends the computer what the jacks give.
    let audio = &m.bus.io.dsp.audio;
    assert_eq!(audio.usb.received.len(), audio.out.len());
    let differ = audio.usb.received.iter().zip(&audio.out).position(|(usb, jacks)| usb[..8] != jacks[..] || usb[8..] != [0.0; 6]);
    assert_eq!(differ, None);
    // The bass drum plays on steps 1, 4, 7 and 14.
    assert_eq!(pulses(&m, &all, 4), (vec![0, 474, 947, 2053], vec![4; 4]));
    assert_eq!(pulses(&m, &all, 0).0.len(), 16);
    assert_eq!(all.len(), 20);
}

/// A second of two tones for EXT IN, 1 kHz on the left and 1.5 kHz on the right, at a quarter of full scale.
fn tones() -> std::sync::Arc<Vec<[f32; 2]>> {
    let wave = |hz: f32, i: usize| 0.25 * (i as f32 * hz * std::f32::consts::TAU / 96_000.0).sin();
    std::sync::Arc::new((0..96_000).map(|i| [wave(1000.0, i), wave(1500.0, i)]).collect())
}

/// How strong a tone is in each output of these samples, best a whole number of 2 ms.
fn strength(sound: &[[f32; 8]], hz: f32) -> [f32; 2] {
    [0, 1].map(|side| {
        let (mut re, mut im) = (0.0, 0.0);
        for (i, s) in sound.iter().enumerate() {
            let (sin, cos) = (i as f32 * hz * std::f32::consts::TAU / 96_000.0).sin_cos();
            (re, im) = (re + s[side] * cos, im + s[side] * sin);
        }
        re.hypot(im) * 2.0 / sound.len() as f32
    })
}

/// What comes out in the next `ms`.
fn heard(m: &mut Machine, ms: u64) -> Vec<[f32; 8]> {
    m.run_dsps();
    m.bus.io.dsp.audio.out.clear();
    run(m, ms);
    m.run_dsps();
    std::mem::take(&mut m.bus.io.dsp.audio.out)
}

/// Opens the kit's settings at an item.
fn kit_setting(m: &mut Machine, item: &str) {
    m.button(front::SHIFT, true);
    run(m, 50);
    tap(m, front::KIT);
    m.button(front::SHIFT, false);
    find(m, item);
}

#[test]
fn ext_in_follows_its_knob_and_keeps_its_sides() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4700);
    m.bus.io.dsp.audio.on = true;
    m.play_ext_in(tones(), true);
    let mut levels = vec![];
    for knob in [0, 64, 128, 255] {
        m.value(front::K_EXT_IN, knob);
        run(&mut m, 200);
        let sound = heard(&mut m, 50);
        let (low, high) = (strength(&sound, 1000.0), strength(&sound, 1500.0));
        assert!(low[1] < 1e-5 && high[0] < 1e-5, "sides mix: {low:?} {high:?}");
        assert!((low[0] - high[1]).abs() < 1e-3 * low[0].max(1e-3), "{low:?} {high:?}");
        levels.push(low[0]);
    }
    assert!(levels[0] < 1e-6 && levels[3] > 0.03, "{levels:?}");
    assert!(levels.windows(2).all(|w| w[1] > 2.0 * w[0]), "{levels:?}");
    // The faster way the app runs the DSPs.
    m.bus.io.dsp.set_live(true);
    run(&mut m, 100);
    let live = strength(&heard(&mut m, 50), 1000.0);
    assert!((live[0] / levels[3] - 1.0).abs() < 0.01 && live[1] < 1e-5, "{live:?}");
    m.bus.io.dsp.audio.ext_in.unplug();
    run(&mut m, 100);
    assert!(strength(&heard(&mut m, 50), 1000.0)[0] < 1e-5);
}

#[test]
fn silence_in_ext_in_changes_nothing() {
    let play = |plugged: bool| {
        let mut m = machine(true)?;
        m.value(front::K_EXT_IN, 255);
        run(&mut m, 4700);
        m.bus.io.dsp.audio.on = true;
        if plugged {
            m.play_ext_in(std::sync::Arc::new(vec![[0.0; 2]; 96]), true);
        }
        m.button(front::START, true);
        run(&mut m, 300);
        Some(std::mem::take(&mut m.bus.io.dsp.audio.out))
    };
    let (Some(with), Some(without)) = (play(true), play(false)) else { return };
    assert!(with.len() > 28_000 && with.iter().flatten().any(|v| *v != 0.0));
    assert!(with == without);
}

#[test]
fn ext_in_set_to_mono_puts_both_jacks_on_both_sides() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4000);
    tap(&mut m, front::UTILITY);
    find(&mut m, "EXT IN:");
    assert!(screen(&m).ends_with("STEREO"), "{}", screen(&m));
    tap(&mut m, front::ENTER);
    find(&mut m, "MONO");
    m.bus.io.dsp.audio.on = true;
    m.play_ext_in(tones(), true);
    run(&mut m, 300);
    let sound = heard(&mut m, 50);
    let [a, b] = strength(&sound, 1000.0);
    let [c, d] = strength(&sound, 1500.0);
    assert!(a > 0.004 && [b, c, d].iter().all(|v| (v / a - 1.0).abs() < 0.01), "{a} {b} {c} {d}");
}

#[test]
fn the_side_chain_ducks_ext_in_under_the_bass_drum() {
    // The tone's level in each 10 ms after START.
    let levels = |depth: bool| {
        let mut m = machine(true)?;
        m.value(front::K_EXT_IN, 255);
        run(&mut m, 4000);
        if depth {
            kit_setting(&mut m, "SideChnSrc");
            assert!(screen(&m).ends_with("BD"), "{}", screen(&m));
            find(&mut m, "SideChnDpt");
            tap(&mut m, front::ENTER);
            m.encoder(0, 63);
            run(&mut m, 100);
            for _ in 0..4 {
                m.encoder(0, 63);
                run(&mut m, 100);
            }
            assert!(screen(&m).ends_with("255"), "{}", screen(&m));
            tap(&mut m, front::ENTER);
            tap(&mut m, front::KIT);
        }
        m.bus.io.dsp.audio.on = true;
        m.play_ext_in(tones(), true);
        run(&mut m, 500);
        m.button(front::START, true);
        let sound = heard(&mut m, 480);
        Some(sound.chunks_exact(960).map(|c| strength(c, 1000.0)[0]).collect::<Vec<_>>())
    };
    let (Some(ducked), Some(plain)) = (levels(true), levels(false)) else { return };
    let least = |s: &[f32]| s.iter().copied().fold(f32::MAX, f32::min);
    // The drum plays on steps 1 and 4, 474 ms apart, and the tone is back just before the second.
    assert!(least(&plain) > 0.03, "{plain:?}");
    assert!(ducked[3..15].iter().all(|&v| v < 0.1 * plain[0]), "{ducked:?}");
    assert!(least(&ducked[45..]) > 0.9 * plain[0], "{ducked:?}");
}

#[test]
fn ext_in_reaches_the_reverb() {
    // What is left of the tone 100 to 200 ms after it ends.
    let tail = |send: bool| {
        let mut m = machine(true)?;
        m.value(front::K_EXT_IN, 255);
        m.value(front::K_REVERB, 255);
        run(&mut m, 4000);
        kit_setting(&mut m, "SideChnDpt");
        find(&mut m, "ReverbSend");
        if send {
            tap(&mut m, front::ENTER);
            for _ in 0..5 {
                m.encoder(0, 63);
                run(&mut m, 100);
            }
            assert!(screen(&m).ends_with("255"), "{}", screen(&m));
        }
        m.bus.io.dsp.audio.on = true;
        run(&mut m, 300);
        m.play_ext_in(tones(), false);
        run(&mut m, 1100);
        Some(heard(&mut m, 100).iter().fold(0.0f32, |p, s| p.max(s[0].abs())))
    };
    let (Some(wet), Some(dry)) = (tail(true), tail(false)) else { return };
    assert!(wet > 0.001 && wet > 20.0 * dry, "{wet} {dry}");
}

/// Runs the DSP programs for a while and returns two voices: one on DSP1 that follows
/// the low tom's notes (47, from step 1), and one on DSP0 that follows the SD note (step 9).
fn listen(m: &mut Machine, ms: u64) -> [Vec<f32>; 2] {
    run(m, ms);
    let audio = &mut m.bus.io.dsp.audio;
    let faults: Vec<_> = audio.cores.iter().filter_map(|c| c.fault.clone()).collect();
    assert_eq!(faults, [""; 0]);
    assert!(audio.cores.iter().all(|c| c.overflows.is_empty()));
    let rows = std::mem::take(&mut audio.probed);
    [0, 1].map(|n| rows.iter().map(|p| p[n]).collect())
}

/// A machine with the dump's kits, its DSPs running and those voices' output words recorded.
fn sounding() -> Option<Machine> {
    let mut m = machine(true)?;
    run(&mut m, 4700);
    let audio = &mut m.bus.io.dsp.audio;
    // Bank 1, 0x2418 as the program writes it.
    audio.probes.extend([(1, 1, 0x418), (0, 1, 0x418)]);
    audio.on = true;
    Some(m)
}

const LOUD: f32 = 0.05;

fn peak(s: &[f32]) -> f32 {
    s.iter().fold(0.0, |m, v| m.max(v.abs()))
}

#[test]
fn drums_sound_where_the_pattern_has_them() {
    let Some(mut m) = sounding() else { return };
    // The filters settle first, as they would when the device is switched on.
    listen(&mut m, 500);
    let [bass, other] = listen(&mut m, 100);
    assert!(bass.len() > 9000 && peak(&bass).max(peak(&other)) < 0.005, "{} {}", peak(&bass), peak(&other));
    m.button(front::START, true);
    run(&mut m, 50);
    m.button(front::START, false);
    let [bass, other] = listen(&mut m, 1500);
    let start = |s: &[f32]| s.iter().position(|v| v.abs() > LOUD).expect("a hit");
    let (first, later) = (start(&bass), start(&other));
    assert!(first < 60 * 96 && peak(&bass) > 0.3, "{first} {}", peak(&bass));
    // Eight sixteenths at 95 beats a minute are 1263 ms.
    let apart = (later - first) as f32 / 96.0;
    assert!((apart - 1263.0).abs() < 25.0 && peak(&other) > 0.3, "{apart} {}", peak(&other));
    // The master output, which the last DSP makes from all of them.
    let out = &m.bus.io.dsp.audio.out;
    assert!(out.iter().any(|s| s[0].abs() > 0.001) && out.iter().all(|s| s[0].abs() < 1.0));
}

#[test]
fn translated_dsp_code_matches_the_interpreter() {
    let sound = |translate: bool| {
        let mut m = sounding()?;
        if !translate {
            m.bus.io.dsp.audio.cores.iter_mut().for_each(|c| c.jit = None);
        }
        m.button(front::START, true);
        run(&mut m, 200);
        Some(std::mem::take(&mut m.bus.io.dsp.audio.out))
    };
    let (Some(a), Some(b)) = (sound(true), sound(false)) else { return };
    assert!(a.len() > 19000 && a.iter().flatten().any(|v| *v != 0.0));
    assert!(a == b, "different at sample {:?}", a.iter().zip(&b).position(|(a, b)| a != b));
}

#[test]
fn more_threads_make_the_same_live_sound() {
    let sound = |crew: bool| {
        let mut m = machine(true)?;
        run(&mut m, 4700);
        let dsp = &mut m.bus.io.dsp;
        dsp.set_live(true);
        dsp.set_crew(crew.then_some(|| ()));
        dsp.audio.on = true;
        m.button(front::START, true);
        // In steps of all lengths, at full quality and less, and with the threads coming and going.
        for step in 0..120 {
            let dsp = &mut m.bus.io.dsp;
            dsp.audio.pace = if step < 80 { 1.0 } else { 0.4 };
            if crew && step % 40 == 20 {
                dsp.set_crew(None);
            } else if crew && step % 40 == 30 {
                dsp.set_crew(Some(|| ()));
            }
            run(&mut m, 1 + step % 5);
            m.run_dsps();
        }
        Some(std::mem::take(&mut m.bus.io.dsp.audio.out))
    };
    let (Some(a), Some(b)) = (sound(false), sound(true)) else { return };
    assert!(a.len() > 25_000 && a.iter().any(|s| s[0].abs() > 0.001));
    assert!(a == b, "different at sample {:?}", a.iter().zip(&b).position(|(a, b)| a != b));
}

/// Live DSPs that fall behind and do many samples at once hear of everything the firmware wrote at the same sample as
/// those that keep up.
#[test]
fn live_sound_is_the_same_however_far_the_dsps_fall_behind() {
    let sound = |every: u64| {
        let mut m = machine(true)?;
        run(&mut m, 4700);
        let dsp = &mut m.bus.io.dsp;
        dsp.set_live(true);
        dsp.audio.on = true;
        let play = |m: &mut Machine, ms: u64| {
            for step in 1..=ms * 96 {
                m.run(1875);
                if step % every == 0 {
                    m.run_dsps();
                }
            }
        };
        for button in [front::KIT, front::START] {
            m.button(button, true);
            play(&mut m, 60);
            m.button(button, false);
            play(&mut m, 200);
        }
        for _ in 0..3 {
            m.encoder(0, 1);
            play(&mut m, 150);
        }
        Some(std::mem::take(&mut m.bus.io.dsp.audio.out))
    };
    // In samples: each, and as seldom as it gets.
    let (Some(often), Some(seldom)) = (sound(1), sound(96)) else { return };
    assert!(often.iter().any(|s| s[0].abs() > 1e-3), "silent");
    assert_eq!(often.len(), seldom.len());
    if let Some(at) = (0..often.len()).find(|&i| often[i].map(f32::to_bits) != seldom[i].map(f32::to_bits)) {
        panic!("differs from sample {at}: {:?} and {:?}", often[at], seldom[at]);
    }
}

/// The first drum of the pattern and what surrounds it, as the app plays it at some pace.
fn live(pace: f64) -> Option<Vec<[f32; 2]>> {
    let mut m = machine(true)?;
    run(&mut m, 4700);
    m.bus.io.dsp.set_live(true);
    m.bus.io.dsp.audio.on = true;
    let (mut stretch, mut heard) = (tr8s_emu::stretch::Stretch::default(), vec![]);
    for ms in 0..400 {
        match ms {
            50 => m.button(front::START, true),
            100 => m.button(front::START, false),
            _ => {}
        }
        let audio = &mut m.bus.io.dsp.audio;
        // The filters settle first.
        audio.pace = if ms < 50 { 1.0 } else { pace };
        let from = audio.at;
        m.run_ms(1);
        m.run_dsps();
        let audio = &mut m.bus.io.dsp.audio;
        let made: Vec<_> = audio.out.drain(..).map(|s| [s[0], s[1]]).collect();
        stretch.fill(&made, (audio.at - from) as usize, &mut heard);
    }
    Some(heard)
}

#[test]
fn live_sound_gets_rougher_but_never_later() {
    let Some(full) = live(1.0) else { return };
    let start = |s: &[[f32; 2]]| s.iter().position(|v| v[0].abs() > 0.002).expect("a drum") as i64;
    let peak = |s: &[[f32; 2]]| s.iter().fold(0.0f32, |m, v| m.max(v[0].abs()));
    for pace in [0.5, 0.2, 0.02] {
        let rough = live(pace).unwrap();
        assert!(rough.len().abs_diff(full.len()) < 96, "{} and {} samples", rough.len(), full.len());
        let late = start(&rough) - start(&full);
        assert!(late.abs() < 3 * 96, "at {pace}, {late} samples late");
        assert!((0.7..1.4).contains(&(peak(&rough) / peak(&full))), "{} and {}", peak(&rough), peak(&full));
    }
}

/// `run` leaves out turns of loops that wait (`skip.rs`), and `run_traced` doesn't.
#[cfg(not(feature = "probe"))] // which has nothing skipped
#[test]
fn skipped_waiting_changes_nothing() {
    let (Some(mut a), Some(mut b)) = (machine(true), machine(true)) else { return };
    let mut both = |ms: u64, what: &str, act: &dyn Fn(&mut Machine)| {
        act(&mut a);
        act(&mut b);
        run(&mut a, ms);
        b.run_traced(ms * b.hz() / 1000, |_, _| ());
        assert_eq!((a.now, a.bus.io.leds.pwm), (b.now, b.bus.io.leds.pwm), "{what}");
        for (a, b) in a.cpu.iter().zip(&b.cpu) {
            // After r14 comes what an instruction leaves behind while it runs.
            assert_eq!((a.pc, &a.r[..15], a.cycles, [a.n, a.z, a.c, a.v]), (b.pc, &b.r[..15], b.cycles, [b.n, b.z, b.c, b.v]), "{what}");
        }
        for (name, start, size) in tr8s_emu::bus::RAM {
            assert!(a.bus.slice(start, size as usize) == b.bus.slice(start, size as usize), "{name} differs after {what}");
        }
        assert!(a.bus.io.qspi.flash.data == b.bus.io.qspi.flash.data, "flash differs after {what}");
    };
    // In pieces, to say where they part.
    (0..45).for_each(|_| both(100, "starting", &|_| ()));
    let mut press = |button: u8, what: &str| {
        both(50, what, &|m| m.button(button, true));
        both(150, what, &|m| m.button(button, false));
    };
    press(front::START, "START");
    (1..4).for_each(|n| press(front::STEP + n, "a pattern change"));
    press(front::KIT, "KIT");
    press(front::WRITE, "WRITE");
    (0..4).for_each(|_| press(front::ENTER, "ENTER"));
    (0..12).for_each(|n| both(53, "a kit change", &|m| m.encoder(0, n % 3 - 1)));
    let skipped: [u64; 3] = std::array::from_fn(|kind| a.cpu.iter().map(|c| c.skipped[kind]).sum());
    assert!(skipped.iter().all(|&n| n > 10_000), "it left out only {skipped:?} turns");
    assert!(b.cpu.iter().all(|c| c.skipped == [0; 3]));
}

/// STOP leaves less to hear when samples were left out, and nothing else changes the level.
#[test]
fn a_tail_fades_only_after_stop_and_only_if_samples_are_missing() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4700);
    m.bus.io.dsp.set_live(true);
    m.bus.io.dsp.audio.on = true;
    let mut tail = tr8s_emu::tail::Tail::default();
    // The lowest and the last gain over some time at some pace.
    let mut gains = |m: &mut Machine, ms: u64, pace: f64| {
        (0..ms).fold([1.0f32; 2], |[low, _], _| {
            let audio = &mut m.bus.io.dsp.audio;
            audio.pace = pace;
            audio.out.clear();
            let from = audio.at;
            m.run_ms(1);
            m.run_dsps();
            let audio = &m.bus.io.dsp.audio;
            let [_, to] = tail.step(m, audio.out.len(), (audio.at - from) as usize);
            [low.min(to), to]
        })
    };
    // Long enough for START to blink.
    gains(&mut m, 600, 1.0);
    m.button(front::START, true);
    gains(&mut m, 60, 0.5);
    m.button(front::START, false);
    assert_eq!(gains(&mut m, 1500, 0.5), [1.0; 2], "while it plays");
    m.button(front::START, true);
    gains(&mut m, 60, 1.0);
    m.button(front::START, false);
    assert_eq!(gains(&mut m, 700, 1.0), [1.0; 2], "at full quality");
    let [_, faded] = gains(&mut m, 1000, 0.5);
    assert!((0.2..0.35).contains(&faded), "{faded} instead of -12 dB");
    // A bass drum by MIDI brings the level back.
    m.midi_in(&[0x99, 36, 100]);
    assert_eq!(gains(&mut m, 60, 0.5)[1], 1.0, "after a note");
    assert!(gains(&mut m, 1000, 0.5)[1] < 0.4);
    // What is in EXT IN isn't a tail.
    m.play_ext_in(tones(), true);
    gains(&mut m, 1, 0.5);
    assert_eq!(gains(&mut m, 500, 0.5), [1.0; 2], "with EXT IN in use");
}

#[test]
fn an_interrupt_keeps_a_condition_that_is_under_way() {
    use tr8s_emu::{bus::Bus, cpu::Cpu};
    let (mut bus, mut cpu) = (Bus::new(), Cpu::new(0));
    // ITT MI, then two moves that must not run, as N is clear.
    for (i, half) in [0xbf44u16, 0x2001, 0x2102, 0xbf00].iter().enumerate() {
        bus.write16(0x2000_0100 + 2 * i as u32, *half);
    }
    bus.write16(0x2000_0200, 0x4770); // BX LR
    for exception in 0..32 {
        bus.write32(0x2000_0400 + 4 * exception, 0x2000_0201);
    }
    cpu.vtor = 0x2000_0400;
    cpu.start(0x2001_0000, 0x2000_0100);
    (cpu.r[0], cpu.r[1]) = (7, 7);
    cpu.step(&mut bus);
    cpu.set_pending(14);
    cpu.service(&mut bus);
    assert_eq!(cpu.ipsr, 14);
    for _ in 0..3 {
        cpu.step(&mut bus);
    }
    assert_eq!((cpu.ipsr, cpu.r[0], cpu.r[1]), (0, 7, 7));
}

#[test]
fn every_stored_kit_plays_without_stopping_a_processor() {
    let Some(mut m) = machine(true) else { return };
    run(&mut m, 4700);
    let dsp = &mut m.bus.io.dsp;
    dsp.set_live(true);
    (dsp.audio.on, dsp.audio.pace) = (true, 0.02);
    tap(&mut m, front::KIT);
    tap(&mut m, front::START);
    // Up through the first kits, then back and on to the last, where the 808 and 909 ones are.
    for step in 0..100 {
        m.encoder(0, if step < 30 { 1 } else { -1 });
        run(&mut m, 60);
        let faults: Vec<_> = m.bus.io.dsp.audio.cores.iter().filter_map(|c| c.fault.clone()).collect();
        assert!(faults.is_empty() && m.stopped().is_none(), "{}: {faults:?} {:?}", screen(&m), m.stopped());
        assert_eq!(m.bus.io.dsp.dspm, IDLE, "{}", screen(&m));
    }
}

/// DSPM switched on with nothing to do, which is why its program isn't run.
const IDLE: tr8s_emu::dsp::Dspm = tr8s_emu::dsp::Dspm { on: true, busy: false, tasks: 0 };

const KIT_808: &str = "TR-8 Kit 1 (808)";
const KIT_909: &str = "TR-8 Kit 2 (909)";

/// The loudest moment of each 50 ms after START, with one track on step 1 of a kit and no effects.
fn drum(kit: &str, track: u8) -> Option<Vec<f32>> {
    drum_with(kit, track, &[])
}

fn drum_with(kit: &str, track: u8, knobs: &[(u8, u8)]) -> Option<Vec<f32>> {
    let mut m = machine(true)?;
    m.bus.io.nor.data = few_samples()?;
    run(&mut m, 4700);
    m.bus.io.dsp.set_live(true);
    m.bus.io.dsp.audio.on = true;
    m.bus.io.dsp.audio.pace = 0.02;
    tap(&mut m, front::PTN_SELECT);
    m.button(front::CLEAR, true);
    run(&mut m, 100);
    tap(&mut m, front::STEP);
    m.button(front::CLEAR, false);
    run(&mut m, 1800);
    tap(&mut m, front::KIT);
    for _ in 0..20 {
        if screen(&m).contains(kit) {
            break;
        }
        m.encoder(0, -1);
        run(&mut m, 200);
    }
    assert!(screen(&m).contains(kit), "{}", screen(&m));
    for button in [front::TR_REC, front::TRACK + track, front::STEP] {
        tap(&mut m, button);
        run(&mut m, 100);
    }
    for &(knob, v) in [(front::K_REVERB, 0), (front::K_DELAY_LEVEL, 0)].iter().chain(knobs) {
        m.value(knob, v);
        run(&mut m, 30);
    }
    // What loading the kit set off dies away first.
    m.bus.io.dsp.audio.pace = 1.0;
    run(&mut m, 1200);
    m.bus.io.dsp.audio.out.clear();
    m.button(front::START, true);
    run(&mut m, 60);
    m.button(front::START, false);
    run(&mut m, 1000);
    Some(m.bus.io.dsp.audio.out.chunks(4800).map(|c| c.iter().fold(0.0, |p: f32, s| p.max(s[0].abs()))).collect())
}

#[test]
fn the_808_snare_and_hat_hit_and_die_away() {
    let tracks = [1, 7].map(|track| std::thread::spawn(move || drum(KIT_808, track)));
    for heard in tracks {
        let Some(heard) = heard.join().unwrap() else { return };
        let peak = heard.iter().fold(0.0f32, |p, &v| p.max(v));
        // A misread choice between curves once made the filters run away to full scale.
        assert!((0.001..0.05).contains(&peak), "{heard:?}");
        assert!(heard[heard.len() - 2] < peak / 10.0, "{heard:?}");
    }
}

#[test]
fn claps_burst_then_die_away() {
    let kits = [KIT_808, KIT_909].map(|kit| std::thread::spawn(move || drum(kit, 6)));
    for heard in kits {
        let Some(heard) = heard.join().unwrap() else { return };
        // Silent when the noise step was read as a halving, and level for 0.7 s when the last step of
        // the envelope's exponential was read as its inverse.
        assert!((0.005..0.05).contains(&heard[1]), "{heard:?}");
        assert!(heard[5] < heard[1] / 10.0, "{heard:?}");
    }
}

#[test]
fn the_909_hats_play_their_recordings() {
    let tracks = [7, 8].map(|track| std::thread::spawn(move || drum(KIT_909, track)));
    let heard = tracks.map(|t| t.join().unwrap());
    let [Some(closed), Some(open)] = heard else { return };
    assert!((0.003..0.05).contains(&closed[0]) && (0.003..0.05).contains(&open[0]), "{closed:?} {open:?}");
    // 8,192 and 24,576 samples at 32.9 kHz: a quarter and three quarters of a second.
    assert!(closed[6] < 1e-5 && open[6] > 1e-4, "{closed:?} {open:?}");
}

#[test]
fn reverb_lingers_and_delay_repeats() {
    let reverb: &[_] = &[(front::K_REVERB, 255)];
    // At 125 beats a minute this is a dotted eighth, 360 ms.
    let delay: &[_] = &[(front::K_DELAY_LEVEL, 255), (front::K_DELAY_FEEDBACK, 100), (front::K_DELAY_TIME, 128)];
    let heard = [&[], reverb, delay].map(|knobs| std::thread::spawn(move || drum_with(KIT_808, 1, knobs)));
    let [Some(dry), Some(reverb), Some(delay)] = heard.map(|t| t.join().unwrap()) else { return };
    let part = |v: &[f32], from: usize, to: usize| v[from..to].iter().fold(0.0f32, |p, &v| p.max(v));
    let hit = part(&dry, 0, 4);
    assert!(part(&dry, 5, 20) < hit / 50.0, "{dry:?}");
    assert!(part(&reverb, 5, 7) > hit / 20.0 && part(&reverb, 17, 20) < part(&reverb, 5, 7) / 3.0, "{reverb:?}");
    // Silence, a quieter repeat, silence, and a quieter one again.
    let (first, second) = (part(&delay, 7, 10), part(&delay, 14, 17));
    assert!(first > hit / 5.0 && first < hit && second > hit / 20.0 && second < first, "{delay:?}");
    assert!(delay[6] < first / 10.0 && delay[13] < second / 5.0, "{delay:?}");
}

/// The loudest and the quietest 50 ms while a stored pattern's kit loads, and while it plays.
fn pattern(step: u8) -> Option<[(f32, f32); 2]> {
    let mut m = machine(true)?;
    m.bus.io.nor.data = few_samples()?;
    run(&mut m, 4700);
    m.bus.io.dsp.set_live(true);
    m.bus.io.dsp.audio.on = true;
    tap(&mut m, front::PTN_SELECT);
    // What the first pattern's kit left behind.
    run(&mut m, 100);
    let mut part = |button: u8, ms: u64| {
        m.bus.io.dsp.audio.out.clear();
        tap(&mut m, button);
        run(&mut m, ms);
        let peaks: Vec<f32> = m.bus.io.dsp.audio.out.chunks(4800).map(|c| c.iter().fold(0.0, |p: f32, s| p.max(s[0].abs()))).collect();
        (peaks.iter().fold(0.0, |a: f32, &b| a.max(b)), peaks.iter().fold(f32::MAX, |a, &b| a.min(b)))
    };
    Some([part(front::STEP + step, 0), part(front::START, 2200)])
}

#[test]
fn patterns_neither_thump_nor_hum() {
    // 5, 7 and 9 hummed at 0.03 to 0.07 while a filter kept an old frequency. 14 thumped at 0.24 while
    // its kit loaded, from what the kit before had left in a voice's memory.
    let steps = [4, 6, 8, 13].map(|step| std::thread::spawn(move || pattern(step)));
    for heard in steps {
        let Some([load, play]) = heard.join().unwrap() else { return };
        assert!(load.0 < 0.001, "{load:?} {play:?}");
        assert!((0.003..0.05).contains(&play.0) && play.1 < 0.003, "{load:?} {play:?}");
    }
}

#[test]
fn stand_ins_play_where_the_dump_ends() {
    let heard = [false, true].map(|on| {
        std::thread::spawn(move || {
            let mut m = machine(true)?;
            let image = m.bus.slice(tr8s_emu::machine::IMAGE_BASE, 0x26_0000).to_vec();
            m.bus.io.nor.data = few_samples()?;
            m.set_stand_ins(on.then_some(&image[..]));
            run(&mut m, 4700);
            m.bus.io.dsp.set_live(true);
            m.bus.io.dsp.audio.on = true;
            tap(&mut m, front::PTN_SELECT);
            tap(&mut m, front::STEP + 14);
            run(&mut m, 200);
            m.bus.io.dsp.audio.out.clear();
            tap(&mut m, front::START);
            run(&mut m, 1500);
            let player = &m.bus.io.dsp.audio.player;
            let peak = m.bus.io.dsp.audio.out.iter().fold(0.0f32, |p, s| p.max(s[0].abs()));
            Some((player.started, player.stood_in, player.missing, peak))
        })
    });
    let [Some(without), Some(with)] = heard.map(|t| t.join().unwrap()) else { return };
    assert!(without.0 > 0 && without.1 == 0 && without.2 > 0, "{without:?}");
    assert!(with.1 > 0 && with.2 == 0 && with.3 > 2.0 * without.3, "{without:?} {with:?}");
}

#[test]
fn the_whole_dump_needs_no_stand_ins() {
    let Some(mut m) = machine(true) else { return };
    let Some(nor) = local(SAMPLES) else { return };
    let image = m.bus.slice(tr8s_emu::machine::IMAGE_BASE, 0x26_0000).to_vec();
    m.bus.io.nor.data = nor;
    m.set_stand_ins(Some(&image));
    run(&mut m, 4700);
    m.bus.io.dsp.set_live(true);
    m.bus.io.dsp.audio.on = true;
    // The pattern that `stand_ins_play_where_the_dump_ends` uses.
    tap(&mut m, front::PTN_SELECT);
    tap(&mut m, front::STEP + 14);
    run(&mut m, 200);
    tap(&mut m, front::START);
    run(&mut m, 1500);
    let player = &m.bus.io.dsp.audio.player;
    assert!(player.started > 0 && player.stood_in == 0 && player.missing == 0, "{} {} {}", player.started, player.stood_in, player.missing);
}

#[test]
fn a_midi_note_plays_its_track_as_loud_as_it_is_hit() {
    let hit = |bytes: &[u8]| {
        let mut m = sounding()?;
        // The filters settle first.
        listen(&mut m, 500);
        m.midi_in(bytes);
        Some(listen(&mut m, 300).map(|v| peak(&v)))
    };
    // Notes 47 and 38 are the low tom and the snare in the saved settings, on channel 10.
    let Some([tom, snare]) = hit(&[0x99, 47, 127]) else { return };
    assert!(tom > LOUD && snare < LOUD / 10.0, "tom {tom} snare {snare}");
    let [soft, _] = hit(&[0x99, 47, 30]).unwrap();
    assert!(soft > LOUD / 10.0 && soft < tom * 0.8, "{soft} against {tom}");
    let [tom, snare] = hit(&[0x99, 38, 127]).unwrap();
    assert!(snare > LOUD && tom < LOUD / 10.0, "tom {tom} snare {snare}");
    let other = hit(&[0x98, 47, 127, 0x98, 38, 127]).unwrap();
    assert!(other.iter().all(|&p| p < LOUD / 10.0), "channel 9 plays {other:?}");
}


/// Other firmware, such as The Construct OS, has neither table, and shows its lights and tempo by ours.
#[test]
fn our_wiring_and_digits_are_those_of_v3_00() {
    let Some(image) = local(IMAGE) else { return };
    assert_eq!(front::find_led_table(&[]), front::find_led_table(&image));
    let ours = tr8s_emu::io::panel::Panel::new(180_000_000);
    let mut theirs = tr8s_emu::io::panel::Panel::new(180_000_000);
    theirs.glyphs.clear();
    theirs.find_glyphs(&image);
    assert_eq!(ours.glyphs, theirs.glyphs);
}

/// The Construct OS 1.6.2, which has none of Roland's code. It mixes in the ARM cores, starts the audio clock itself,
/// and puts its sound out from DSP4.
#[test]
fn the_construct_os_plays_and_lights_up() {
    let Some(file) = local("construct.bin") else { return };
    let image = tr8s_emu::firmware::image(file).unwrap();
    let mut m = Machine::new(&image, flash_for(&image, None));
    m.bus.io.dsp.audio.on = true;
    run(&mut m, 1400);
    assert_eq!(screen(&m), "TR-REC:   1-01 A|CLUBBED TO DEATH");
    // 102.0
    assert_eq!(m.bus.io.panel.digits.map(|d| d.segments), [0x06, 0x3f, 0xdb, 0x3f]);
    let lights = |m: &Machine| (0..front::LEDS).filter(|&n| m.led(n as u8) > 0).count();
    assert!(lights(&m) > 40, "{}", lights(&m));
    m.bus.io.dsp.audio.out.clear();
    tap(&mut m, front::START);
    run(&mut m, 600);
    assert_eq!(screen(&m), "TR-REC:>  1-01 A|CLUBBED TO DEATH");
    let peak = m.bus.io.dsp.audio.out.iter().fold(0f32, |p, s| p.max(s[0].abs()));
    assert!((0.003..0.1).contains(&peak), "{peak}");
}

/// Both firmwares, with the processors' code translated and not. They have to agree after every turn of the cores.
#[cfg(all(target_arch = "aarch64", target_os = "macos", not(feature = "probe")))]
#[test]
fn translated_code_runs_firmware_as_the_interpreter_does() {
    fn state(m: &Machine) -> Vec<u32> {
        m.cpu.iter().flat_map(|c| {
            let flags = [c.n, c.z, c.c, c.v, c.q].map(u32::from);
            c.r[..15].iter().chain(&c.s).chain(&flags).copied().chain([c.pc, c.it as u32, c.fpscr, c.control, c.ipsr as u32, c.cycles as u32]).collect::<Vec<_>>()
        }).collect()
    }
    for (name, start, ms) in [("construct.bin", 1300, 2000), (IMAGE, 4000, 4700)] {
        let Some(file) = local(name) else { continue };
        let image = tr8s_emu::firmware::image(file).unwrap();
        let mut both = [false, true].map(|on| {
            let mut m = Machine::new(&image, flash_for(&image, None));
            m.bus.translate(on);
            m
        });
        for at in 0..ms {
            for _ in 0..900 {
                both.iter_mut().for_each(|m| m.run(200));
                let [plain, quick] = &both;
                assert!(state(plain) == state(quick), "{name} at {at} ms: {:x?} {:x?}", state(plain), state(quick));
            }
            for m in &mut both {
                if at == start || at == start + 60 {
                    m.button(front::START, at == start);
                }
            }
            if at % 100 == 0 {
                let [plain, quick] = &mut both;
                for (from, size) in [(0x0100_0000, 0x20_0000), (0x2000_0000, 0x10_0000), (0x6000_0000, 0x200_0000)] {
                    assert!(plain.bus.slice(from, size) == quick.bus.slice(from, size), "{name}: RAM at {from:x} by {at} ms");
                }
            }
        }
    }
}
