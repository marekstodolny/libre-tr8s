mod bench;

use tr8s_emu::card::{Card, Shared, save};
use tr8s_emu::machine::Machine;
use tr8s_emu::memory::{self, Memory};

const USAGE: &str = "usage: tr8s boot FIRMWARE.bin [MS] [--flash DUMP.bin] [--nor DUMP.bin] [--at MS:ACTION]...\n       tr8s usb FIRMWARE.bin [--flash DUMP.bin] [--nor DUMP.bin]\n       tr8s bench FIRMWARE.bin [--flash DUMP.bin] [--nor DUMP.bin] [--patterns 1-01,2-12 | --scan | --kits] [--ms MS]\n       tr8s --version";

/// The bytes of a MIDI message written in hex, as in 99247f or 99.24.7f.
fn midi_bytes(hex: &str) -> Vec<u8> {
    let digits: Vec<char> = hex.chars().filter(|c| !matches!(c, '.' | ' ')).collect();
    digits.chunks(2).map(|d| u8::from_str_radix(&String::from_iter(d), 16).expect("MIDI bytes in hex")).collect()
}

/// A card from an image file, or a new one for `blank:MB`.
fn card(from: &str) -> Shared {
    Card::named(from).unwrap_or_else(|e| panic!("SD card {from}: {e}")).share()
}

fn fail(why: impl std::fmt::Display) -> ! {
    eprintln!("{why}");
    std::process::exit(1)
}

fn read(path: &String) -> Vec<u8> {
    std::fs::read(path).unwrap_or_else(|e| fail(format!("{path}: {e}")))
}

/// The main image in the file that the arguments start with.
fn main_image(args: &[String]) -> Vec<u8> {
    let Some(path) = args.first() else { fail(USAGE) };
    tr8s_emu::firmware::image(read(path)).unwrap_or_else(|e| fail(format!("{path}: {e}")))
}

/// Runs at the device's own speed until stopped, with USB connected and its MIDI ports open to other
/// Mac programs.
#[cfg(target_os = "macos")]
fn usb(args: &[String]) {
    use std::time::{Duration, Instant};
    let image = main_image(args);
    let option = |name: &str| args.windows(2).find(|w| w[0] == name).map(|w| read(&w[1]));
    let mut m = Machine::new(&image, tr8s_emu::machine::flash_for(&image, option("--flash")));
    if let Some(nor) = option("--nor") {
        m.bus.io.nor.data = nor;
    }
    let mut ports = tr8s_emu::mac::UsbPorts::new().unwrap_or_else(|e| fail(e));
    m.usb_plug(true);
    let mut shown = [String::new(), String::new()];
    let mut from = Instant::now();
    println!("Running with USB connected. Stop with Control-C.");
    while m.stopped().is_none() {
        m.run_ms(1);
        if ports.exchange(&mut m) {
            match (&ports.failure, ports.names()) {
                (Some(why), _) => println!("No MIDI ports: {why}"),
                (_, []) => println!("MIDI ports closed"),
                (_, names) => println!("MIDI ports open: {}", names.join(", ")),
            }
        }
        let text = m.bus.io.lcd.text();
        if text != shown {
            println!("[{}] [{}]", text[0], text[1]);
            shown = text;
        }
        let due = from + Duration::from_secs_f64(m.now as f64 / m.hz() as f64);
        let now = Instant::now();
        if now > due + Duration::from_millis(100) {
            // Too far behind to catch up, or the Mac slept: carry on from here.
            from += now - due;
        }
        std::thread::sleep(due.saturating_duration_since(now));
    }
    fail(format!("{:x?}", m.stopped()));
}

#[cfg(not(target_os = "macos"))]
fn usb(_: &[String]) {
    fail("tr8s usb needs a Mac");
}

/// Times the emulator. `--patterns 1-05,2-12` chooses, and `--ms` says how long each plays. `--scan`
/// ranks them all.
fn measure(args: &[String]) {
    let image = main_image(args);
    let option = |name: &str| args.windows(2).find(|w| w[0] == name).map(|w| &w[1]);
    let (flash, nor) = (option("--flash").map(read), option("--nor").map(read));
    let new = || {
        let mut m = Machine::new(&image, tr8s_emu::machine::flash_for(&image, flash.clone()));
        if let Some(nor) = &nor {
            m.bus.io.nor.data = nor.clone();
        }
        m
    };
    let ms = option("--ms").map(|s| s.parse().expect("milliseconds"));
    if args.iter().any(|a| a == "--scan") {
        return bench::scan(new, ms.unwrap_or(1500));
    }
    if args.iter().any(|a| a == "--kits") {
        return bench::kits(new, 5);
    }
    let number = |s: &str| {
        let (bank, n) = s.split_once('-').unwrap_or(("1", s));
        let part = |s: &str, most: u8| s.parse::<u8>().ok().filter(|n| (1..=most).contains(n));
        part(bank, 8).zip(part(n, 16)).map(|(bank, n)| 16 * (bank - 1) + n - 1).expect("a pattern from 1-01 to 8-16")
    };
    let patterns: Vec<u8> = option("--patterns").map_or("1-01,1-04,2-12", |s| s).split(',').map(number).collect();
    bench::run(new, &patterns, ms.unwrap_or(1500));
}

/// Runs an image for a while and prints where it got to.
fn boot(args: &[String]) {
    let image = main_image(args);
    let ms: u64 = args.get(1).map_or(1000, |s| s.parse().unwrap());
    let option = |name: &str| args.windows(2).find(|w| w[0] == name).map(|w| std::path::Path::new(&w[1]));
    let dump = option("--flash").map(|p| std::fs::read(p).expect("flash dump"));
    // --memory FILE goes on from what the firmware saved there before, if the file exists, and saves to it
    // when the run ends. --flash-save FILE writes the whole boot flash as it is then, like a dump.
    let inputs = [Some(std::path::Path::new(&args[0])), option("--flash"), option("--nor")];
    for out in [option("--memory"), option("--flash-save")].into_iter().flatten() {
        let same = |a: &std::path::Path| std::fs::canonicalize(a).is_ok_and(|a| std::fs::canonicalize(out).is_ok_and(|b| a == b));
        assert!(!inputs.iter().flatten().any(|i| same(i)), "{} is a file this run starts from, and those are never changed", out.display());
    }
    let memory = option("--memory").map(|path| {
        let new = Memory::new(memory::sum(&image), memory::sum_of(dump.as_deref()));
        let mut old = match std::fs::read(path) {
            Ok(bytes) => Memory::read(&bytes).unwrap_or_else(|e| panic!("{}: {e}", path.display())),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return (path, new),
            Err(e) => panic!("{}: {e}", path.display()),
        };
        assert!(old.dump == new.dump, "{} belongs to another --flash dump", path.display());
        if old.image != new.image {
            println!("{} was saved by another firmware image", path.display());
        }
        old.image = new.image;
        (path, old)
    });
    let saved = match &memory {
        Some((_, saved)) => Some(saved.boot_flash(dump)),
        None => dump,
    };
    let flash = tr8s_emu::machine::flash_for(&image, saved);
    let mut m = Machine::new(&image, flash);
    if let Some(i) = args.iter().position(|a| a == "--nor") {
        m.bus.io.nor.data = std::fs::read(&args[i + 1]).expect("NOR dump");
    }
    if let Some((_, saved)) = &memory {
        saved.put_samples(&mut m.bus.io.nor);
    }
    // --sd IMAGE puts an SD card in, or --sd blank:MB one without a file system. Only --sd-save FILE
    // writes what the firmware stored on it, when the run ends.
    if let Some(w) = args.windows(2).find(|w| w[0] == "--sd") {
        m.insert_card(Some(card(&w[1])));
    }
    // --stand-ins plays made-up sounds for recordings the dump lacks.
    if args.iter().any(|a| a == "--stand-ins") {
        m.set_stand_ins(Some(&image));
    }
    // --dsp-log FILE lists every write to the DSP cluster.
    let log = args.windows(2).find(|w| w[0] == "--dsp-log").map(|w| w[1].clone());
    m.bus.io.dsp.log = log.as_ref().map(|_| vec![]);
    // --wav FILE[:FROM_MS] runs the DSP programs from then on and records their output.
    let file_from = |option: &str| {
        args.windows(2).find(|w| w[0] == option).map(|w| match w[1].rsplit_once(':') {
            Some((f, t)) => (f.to_string(), t.parse().expect("milliseconds")),
            None => (w[1].clone(), 0u64),
        })
    };
    let wav = file_from("--wav");
    // --usb-wav FILE[:FROM_MS] plugs a computer in and records the 14 channels it receives from then on.
    let usb_wav = file_from("--usb-wav");
    if usb_wav.is_some() {
        m.usb_plug(true);
        m.usb_audio(14);
    }
    if args.iter().any(|a| a == "--live") {
        // The cheaper sums the app uses to keep up with real time.
        m.bus.io.dsp.set_live(true);
        // --crew does it on three threads, as the app does. The sound is the same.
        m.bus.io.dsp.set_crew(args.iter().any(|a| a == "--crew").then_some(tr8s_emu::urgent));
    }
    // --pace SHARE, with --live, runs only that share of the samples and fills out the rest.
    let pace = args.windows(2).find(|w| w[0] == "--pace").map(|w| w[1].parse().expect("share"));
    m.bus.io.dsp.audio.pace = pace.unwrap_or(1.0);
    let mut before = 0;
    let (mut stretch, mut filled) = (tr8s_emu::stretch::Stretch::default(), vec![]);
    let mut tail = tr8s_emu::tail::Tail::default();
    // --no-jit runs the processors and the DSPs in their interpreters, which the translated code must match.
    if args.iter().any(|a| a == "--no-jit") {
        #[cfg(translates)]
        m.bus.translate(false);
        m.bus.io.dsp.audio.cores.iter_mut().for_each(|c| c.jit = None);
    }
    if wav.is_some() || usb_wav.is_some() {
        // --dsp-trace DSP:FROM:TO[:AT,AT] lists the instructions of those samples, or only those at
        // the given addresses (hex).
        for w in args.windows(2).filter(|w| w[0] == "--dsp-trace") {
            let v: Vec<&str> = w[1].split(':').collect();
            let core = &mut m.bus.io.dsp.audio.cores[v[0].parse::<usize>().unwrap()];
            core.trace = v[1].parse().unwrap()..v[2].parse().unwrap();
            if let Some(at) = v.get(3) {
                core.trace_at = at.split(',').map(|x| usize::from_str_radix(x, 16).unwrap()).collect();
            }
        }
        // --probe DSP:WORD records a data word (hex, as programs name it) beside the output.
        for w in args.windows(2).filter(|w| w[0] == "--probe") {
            let (n, at) = w[1].split_once(':').expect("DSP:WORD");
            let at = usize::from_str_radix(at, 16).unwrap();
            m.bus.io.dsp.audio.probes.push((n.parse().unwrap(), at >> 13, at & 0x1fff));
        }
    }
    // --calls CORE:FROM_MS:TO_MS lists the calls a core makes outside interrupts.
    let calls = args.windows(2).find(|w| w[0] == "--calls").map(|w| {
        let v: Vec<u64> = w[1].split(':').map(|x| x.parse().unwrap()).collect();
        (v[0] as usize, v[1], v[2])
    });
    // --at MS:ACTION:NAME[:VALUE], repeatable: tap, down, up (buttons), knob, turn (encoders), pad,
    // midi:99247f (bytes to MIDI IN, in hex), clock:120 (MIDI clocks to it at that tempo; 0 stops them),
    // usb:in, usb:out (a simulated computer), usb-midi:99247f[:CABLE] (MIDI from that computer),
    // usb-audio:14, usb-audio:2, usb-audio:0 (it asks for that many channels, or stops),
    // card:in:IMAGE and card:out, ext-in:once:FILE, ext-in:loop:FILE and ext-in:out.
    let mut script: Vec<(u64, String)> = vec![];
    for w in args.windows(2).filter(|w| w[0] == "--at") {
        let (t, rest) = w[1].split_once(':').expect("MS:ACTION");
        let t = t.parse().expect("milliseconds");
        match rest.strip_prefix("tap:") {
            Some(b) => script.extend([(t, format!("down:{b}")), (t + 60, format!("up:{b}"))]),
            None => script.push((t, rest.into())),
        }
    }
    // --ext-in FILE[:FROM_MS] plays a WAV file into EXT IN once, from the start or from then on.
    if let Some(w) = args.windows(2).find(|w| w[0] == "--ext-in") {
        let (file, from) = w[1].rsplit_once(':').and_then(|(f, t)| Some((f, t.parse().ok()?))).unwrap_or((&w[1], 0));
        script.push((from, format!("ext-in:once:{file}")));
    }
    // --replay LOG does over the controls of the last run in the app's log.
    if let Some(w) = args.windows(2).find(|w| w[0] == "--replay") {
        let log = String::from_utf8_lossy(&std::fs::read(&w[1]).expect("log")).into_owned();
        let last = log.rfind("RUN ").map_or("", |at| &log[at..]);
        for line in last.lines().filter_map(|l| l.strip_prefix("AT ")) {
            let (t, what) = line.split_once(':').expect("MS:ACTION");
            script.push((t.parse().expect("milliseconds"), what.into()));
        }
    }
    script.sort_by_key(|s| s.0);
    let mut script = script.into_iter().peekable();
    let lights = args.iter().any(|a| a == "--lights");
    let mut lit = [0u8; tr8s_emu::front::LEDS];
    let mut last_pc = (0u32, 0u32);
    let mut shown = [String::new(), String::new()];
    let start = std::time::Instant::now();
    let mut hist = [(); 2].map(|_| std::collections::HashMap::<u32, u32>::new());
    for _ in 0..ms {
        let at = m.now * 1000 / m.hz();
        m.bus.io.dsp.audio.on |= [&wav, &usb_wav].into_iter().flatten().any(|w| at >= w.1);
        m.bus.io.dsp.audio.usb.record = usb_wav.as_ref().is_some_and(|w| at >= w.1);
        while let Some((_, what)) = script.next_if(|s| s.0 <= at) {
            println!("{at:>6} ms  {what}");
            let p: Vec<&str> = what.split(':').collect();
            match p[0] {
                "down" | "up" => m.button(tr8s_emu::front::button_named(p[1]).expect("button"), p[0] == "down"),
                "knob" => m.value(u8::from_str_radix(p[1], 16).unwrap(), p[2].parse().unwrap()),
                "turn" => m.encoder(p[1].parse().unwrap(), p[2].parse().unwrap()),
                "usb" => m.usb_plug(p[1] == "in"),
                "usb-audio" => m.usb_audio(p[1].parse().expect("channels")),
                "usb-from-mac" => {
                    println!("           the Mac's sound over USB isn't in the log; silent here");
                    m.usb_audio(if p[1] == "on" { tr8s_emu::dsp::usb::TO_COMPUTER } else { 0 });
                }
                "usb-midi" => m.usb_send(p.get(2).map_or(0, |c| c.parse().expect("cable")), &midi_bytes(p[1])),
                "card" => drop(m.insert_card(what.strip_prefix("card:in:").map(card))),
                "ext-in" => match (p[1], what.splitn(3, ':').nth(2)) {
                    (how @ ("once" | "loop"), Some(file)) => m.play_ext_in(sound(file), how == "loop"),
                    ("out", _) => m.bus.io.dsp.audio.ext_in.unplug(),
                    // The app's log can't say what came in.
                    ("live", _) => println!("           EXT IN had live sound, which isn't in the log; silent here"),
                    _ => panic!("unknown action {what}"),
                },
                "pad" => m.pad(p[1].parse().unwrap()),
                "poke" => (u32::from_str_radix(p[1], 16).expect("address in hex")..).zip(midi_bytes(p[2])).for_each(|(at, b)| m.bus.write8(at, b)),
                "midi" => m.midi_in(&midi_bytes(p[1])),
                "clock" => m.midi_clock(p[1].parse().expect("beats a minute")),
                _ => panic!("unknown action {what}"),
            }
        }
        if calls.is_some_and(|(_, from, to)| (from..to).contains(&at)) {
            let core = calls.unwrap().0;
            let cycles = m.hz() / 1000;
            m.run_traced(cycles, |c, bus| {
                if c.id == core && c.ipsr == 0 {
                    // A call lands with the link register just behind the last instruction.
                    let (last, op) = last_pc;
                    if (op & 0xf800_d000 == 0xf000_d000 || op & 0xff80 == 0x4780) && c.pc != last + 2 && c.pc != last + 4 {
                        println!("  call {last:08x} -> {:08x} ({:x}, {:x}, {:x}, {:x}) sp {:08x}", c.pc, c.r[0], c.r[1], c.r[2], c.r[3], c.r[13]);
                    }
                    let first = bus.read16(c.pc) as u32;
                    last_pc = (c.pc, if first >> 11 >= 0x1d { first << 16 | bus.read16(c.pc + 2) as u32 } else { first });
                }
            });
        } else {
            m.run_ms(1);
        }
        if pace.is_some() && m.bus.io.dsp.audio.on {
            m.run_dsps();
            let made: Vec<_> = m.bus.io.dsp.audio.out.drain(..).map(|s| [s[0], s[1]]).collect();
            let (due, start) = ((m.bus.io.dsp.audio.at - before) as usize, filled.len());
            stretch.fill(&made, due, &mut filled);
            tr8s_emu::tail::fade(&mut filled[start..], tail.step(&m, made.len(), due));
        }
        before = m.bus.io.dsp.audio.at;
        let text = m.bus.io.lcd.text();
        if text != shown {
            println!("{:>6} ms  [{}] [{}]", m.now * 1000 / m.hz(), text[0], text[1]);
            if args.iter().any(|a| a == "--codes") {
                println!("           {:02x?}", [m.bus.io.lcd.row(0), m.bus.io.lcd.row(1)].concat().iter().filter(|c| !(0x20..0x7f).contains(*c)).collect::<Vec<_>>());
            }
            shown = text;
        }
        if lights {
            let now: [u8; tr8s_emu::front::LEDS] = std::array::from_fn(|n| m.led(n as u8));
            let changed: Vec<_> = (0..now.len()).filter(|&n| now[n] != lit[n]).map(|n| format!("{n}={}", now[n])).collect();
            if !changed.is_empty() {
                println!("{:>6} ms  lights {}", m.now * 1000 / m.hz(), changed.join(" "));
            }
            lit = now;
        }
        for c in &m.cpu {
            if !c.held_in_reset {
                *hist[c.id].entry(if c.sleeping { 0 } else { c.pc }).or_default() += 1;
            }
        }
        if m.stopped().is_some() {
            break;
        }
    }
    println!("{} ms emulated in {:?}", m.now * 1000 / m.hz(), start.elapsed());
    for c in &m.cpu {
        println!("core {}: pc {:08x} lr {:08x} sp {:08x} ipsr {} sleeping {} stop {:x?}", c.id, c.pc, c.r[14], c.r[13], c.ipsr, c.sleeping, c.stop);
        println!("  registers: {}", c.r[..13].iter().map(|r| format!("{r:08x}")).collect::<Vec<_>>().join(" "));
        let mut h: Vec<_> = hist[c.id].iter().collect();
        h.sort_by_key(|x| std::cmp::Reverse(x.1));
        println!("  sampled: {}", h.iter().take(12).map(|(p, n)| format!("{p:08x}:{n}")).collect::<Vec<_>>().join(" "));
        let t: Vec<_> = (0..24).map(|i| format!("{:08x}", c.trail[(c.trail_at + 40 + i) & 63])).collect();
        println!("  trail: {}", t.join(" "));
        let taken: Vec<_> = c.taken.iter().enumerate().filter(|x| *x.1 > 0).map(|(n, k)| format!("{}:{k}", n as i32 - 16)).collect();
        println!("  irqs taken: {}  systick load {}", taken.join(" "), c.syst_load);
    }
    let io = &m.bus.io;
    println!("lcd on {} commands {} writes {}; led writes {}; panel received {} {:02x?} digits {:02x?}", io.lcd.on, io.lcd.commands, io.lcd.writes, io.leds.writes, io.panel.from_host, io.panel.unknown, io.panel.digits);
    for (n, s) in io.sent.iter().enumerate().filter(|s| !s.1.is_empty()) {
        println!("serial {n}: {} bytes: {}", s.len(), s.iter().rev().take(60).rev().map(|b| format!("{}:{:02x}", b.0 / (m.hz() / 1000), b.1)).collect::<Vec<_>>().join(" "));
    }
    println!("DSPM {:?}", io.dsp.dspm);
    if io.usb.host.plugged() {
        println!("usb: {:x?} {:x?}", io.usb.host.device(), io.usb.host.failure);
        for (at, cable, bytes) in m.take_usb() {
            println!("  {at} ms cable {cable} {bytes:02x?}");
        }
    }
    let io = &m.bus.io;
    println!("idle dma {:x?}; unknown flash commands {:02x?}; flash blocks written {:x?}", io.idle_dma, io.qspi.flash.unknown, io.qspi.flash.dirty);
    if let Some(card) = io.sd.card() {
        let card = card.lock().unwrap();
        println!("sd card: {} commands, {} blocks read, {} written, {} changed; unknown commands {:x?}{}", io.sd.commands, io.sd.blocks_read, io.sd.blocks_written, card.changed(), io.sd.unknown, card.fault.as_ref().map(|f| format!("; image: {f}")).unwrap_or_default());
    }
    // Dump memory: --peek ADDR:WORDS (hex), repeatable.
    for w in args.windows(2).filter(|w| w[0] == "--peek") {
        let (a, n) = w[1].split_once(':').unwrap();
        let (a, n) = (u32::from_str_radix(a, 16).unwrap(), u32::from_str_radix(n, 16).unwrap());
        for i in 0..n {
            if i % 8 == 0 {
                print!("\n{:08x} ", a + 4 * i);
            }
            print!(" {:08x}", m.bus.peek32(a + 4 * i));
        }
        println!();
    }
    if let Some((path, _)) = wav {
        m.run_dsps();
        let audio = &m.bus.io.dsp.audio;
        println!("{} recordings started, {} of them as stand-ins and {} missing from the sample store", audio.player.started, audio.player.stood_in, audio.player.missing);
        for c in &audio.cores {
            println!("DSP{}: {:.0} instructions a sample{}", c.n, c.executed as f64 / c.t.max(1) as f64, c.fault.as_ref().map(|f| format!("; stopped: {f}")).unwrap_or_default());
            let mut over: Vec<_> = c.overflows.iter().collect();
            over.sort_by_key(|o| o.1.0);
            for (pc, (t, n)) in over.iter().take(5) {
                println!("  overflow at {:04x}: first in sample {t}, {n} times", **pc as usize * 2);
            }
            for ((w, pc), n) in &c.unknown {
                println!("  transfer {w:04x} at {:04x} ran {n} times", *pc as usize * 2);
            }
        }
        let heard: Vec<_> = match pace {
            Some(_) => filled.iter().map(|s| [s[0], s[1], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]).collect(),
            None => audio.out.clone(),
        };
        for ch in 0..8 {
            let peak = heard.iter().fold(0f32, |p, s| p.max(s[ch].abs()));
            println!("  output {ch}: peak {peak}");
        }
        for (i, p) in audio.probes.iter().enumerate() {
            let v = || audio.probed.iter().map(|r| r[i]);
            println!("  probe {}:{:04x}: {} to {}", p.0, p.1 << 13 | p.2, v().fold(f32::MAX, f32::min), v().fold(f32::MIN, f32::max));
            std::fs::write(format!("{path}.{i}.wav"), tr8s_emu::wav::stereo(v().map(|x| [x, 0.0]).collect::<Vec<_>>().into_iter())).expect("WAV");
        }
        std::fs::write(path, tr8s_emu::wav::stereo(heard.iter().map(|s| [s[0], s[1]]))).expect("WAV");
    }
    if let Some((path, _)) = usb_wav {
        m.run_dsps();
        let received = &m.bus.io.dsp.audio.usb.received;
        println!("the computer received {} samples over USB", received.len());
        if received.is_empty() {
            println!("  nothing: {}", m.bus.io.usb.host.failure.as_deref().unwrap_or("it had not found the TR-8S, or asked for no audio"));
        }
        for (ch, name) in tr8s_emu::dsp::usb::CHANNELS.iter().enumerate() {
            println!("  channel {:2} {name:<6} peak {}", ch + 1, received.iter().fold(0f32, |p, s| p.max(s[ch].abs())));
        }
        println!("  names from BD on hold with USB Audio at INDIV; at ASGN they are ASSIGN OUT 1 to 6, then silence");
        std::fs::write(path, tr8s_emu::wav::float(received.iter().copied())).expect("WAV");
    }
    // --triggers lists the pulses on TRIGGER OUT, and those on ASSIGN OUT 1 to 6 while --wav runs the DSPs.
    if args.iter().any(|a| a == "--triggers") {
        m.run_dsps();
        let per_ms = m.hz() as f64 / 1000.0;
        let pulses = m.take_triggers();
        println!("{} trigger pulses{}", pulses.len(), if m.bus.io.dsp.audio.on { "" } else { "; ASSIGN OUT needs --wav" });
        for p in pulses {
            println!("  {:>10.3} ms  {}  {:.3} ms", p.start as f64 / per_ms, tr8s_emu::io::triggers::JACKS[p.jack], p.length as f64 / per_ms);
        }
    }
    if let (Some(path), Some(writes)) = (log, &m.bus.io.dsp.log) {
        std::fs::write(path, writes.iter().map(|(t, a, v)| format!("{t} {a:08x} {v:08x}\n")).collect::<String>()).expect("log");
    }
    // --dsp-dump FILE writes the DSP cluster's memory, 0x41100000 to 0x419FFFFF.
    if let Some(w) = args.windows(2).find(|w| w[0] == "--dsp-dump") {
        let bytes: Vec<u8> = m.bus.io.dsp.mem.iter().flat_map(|w| w.to_le_bytes()).collect();
        std::fs::write(&w[1], bytes).expect("dump");
    }
    if let Some(w) = args.windows(2).find(|w| w[0] == "--sd-save") {
        save(m.bus.io.sd.card().expect("a card in the slot"), w[1].as_ref()).expect("SD card image");
    }
    if let Some(path) = option("--flash-save") {
        memory::replace(path, &m.bus.io.qspi.flash.data).expect("flash dump");
    }
    if let Some((path, mut saved)) = memory {
        if m.stopped().is_some() {
            println!("memory not saved, as the firmware stopped and may have been writing");
        } else if saved.collect(&mut m) {
            saved.write(path).expect("saved memory");
            println!("memory saved, {} KB changed in all", saved.size() >> 10);
        }
    }
    if args.iter().any(|a| a == "--io") {
        for (a, s) in m.bus.io.seen() {
            if (0x40068..0x4006d).contains(&(a >> 12)) || a >> 12 == 0x40010 || a >> 12 == 0x40026 {
                continue;
            }
            println!("{a:08x} r{:<7} w{:<7} last {:08x} pc {:08x} {:08x} cores {}", s.reads, s.writes, s.last, s.first_pc, s.last_pc, s.cores);
        }
    }
}

/// A WAV file for EXT IN.
fn sound(path: &str) -> std::sync::Arc<Vec<[f32; 2]>> {
    let file = std::fs::read(path).unwrap_or_else(|e| panic!("{path}: {e}"));
    std::sync::Arc::new(tr8s_emu::wav::read(&file).unwrap_or_else(|e| panic!("{path}: {e}")))
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("boot") => boot(&args[1..]),
        Some("usb") => usb(&args[1..]),
        Some("bench") => measure(&args[1..]),
        Some("--version" | "-V") => println!("tr8s {}", env!("CARGO_PKG_VERSION")),
        _ => eprintln!("{USAGE}"),
    }
}
