//! Runs the machine at the device's own speed on its own thread, and publishes what the panel shows.
use crate::input::Plug;
use crate::keeper::Keeper;
use crate::live::{Live, To};
use crate::usb_device::FromMac;
use crate::log::Log;
use crate::midi::{self, Port, Timing};
use std::collections::VecDeque;
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tr8s_emu::{card, front};
use tr8s_emu::dsp::usb::TO_COMPUTER;
use tr8s_emu::bus::RAM;
use tr8s_emu::mac::UsbPorts;
use tr8s_emu::io::lcd::Lcd;
use tr8s_emu::io::triggers::{JACKS, Pulse};
use tr8s_emu::machine::{Machine, V300_SHA256, flash_for};
use tr8s_emu::memory::Memory;

/// Shortest press, in emulated milliseconds. SHIFT and CLEAR are polled, so a click must last.
const MIN_HOLD: u64 = 40;
const MIDI_KEPT: usize = 200;

pub enum Command {
    Button(u8, bool),
    Value(u8, u8),
    Encoder(usize, i8),
    Pad(u8),
    /// Bytes for the MIDI IN socket, and when they came.
    Midi(Instant, Vec<u8>),
    /// Put this card in the slot, in place of any that is there, or take it out.
    Card(Option<Slot>),
    Pause(bool),
    /// Plug this into EXT IN, in place of anything there, or leave the sockets empty.
    ExtIn(Option<Plug>),
    /// Write the boot flash as it is now to a new file.
    Dump(std::path::PathBuf),
    /// Save what is left, and end.
    Quit,
    /// Plug a simulated computer into the USB socket, or pull it out.
    Usb(bool),
    /// Have the simulated computer play this to the TR-8S, or nothing.
    FromMac(Option<FromMac>),
    /// Make sound and send it there, or stop the DSPs and save their work.
    Sound(Option<To>),
    /// Whether to play the mix on this Mac too while sound goes to USB.
    Also(bool),
    /// Keep what is heard, or stop and hand it over.
    Record(bool),
    /// Read this much of the memory: `ram`, `boot_flash` or `sample_flash`.
    Look { space: String, at: u32, length: usize, reply: Sender<Result<Vec<u8>, String>> },
    /// Write to RAM, and answer with nothing.
    Poke { at: u32, bytes: Vec<u8>, reply: Sender<Result<Vec<u8>, String>> },
}

/// A card and what to call it: a path, or `blank:MB`.
#[derive(Clone)]
pub struct Slot {
    pub name: String,
    pub card: card::Shared,
}

impl Slot {
    /// Whether the firmware wrote something that no file has.
    pub fn unsaved(&self) -> bool {
        self.card.lock().unwrap().changed() > 0
    }

    pub fn about(&self) -> String {
        let c = self.card.lock().unwrap();
        let size = bytes(c.size());
        if c.changed() > 0 { format!("{size}, {} not saved", bytes(c.changed() as u64 * card::BLOCK as u64)) } else { size }
    }
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// Devices are left alone: reading some of their registers changes them.
fn in_ram(at: u32, length: usize) -> Result<(), String> {
    let end = u64::from(at) + length as u64;
    let inside = RAM.iter().any(|&(_, base, size)| at >= base && end <= u64::from(base) + u64::from(size));
    if inside { Ok(()) } else { Err(format!("{at:#010x} and the {length} bytes from there aren't all in RAM.")) }
}

/// A size to read, in the units of 1024 that card images come in.
pub fn bytes(n: u64) -> String {
    let (unit, name) = match n {
        0x4000_0000.. => (30, "GB"),
        0x10_0000.. => (20, "MB"),
        _ => (10, "KB"),
    };
    let v = n as f64 / (1u64 << unit) as f64;
    if v.fract() < 0.05 || v >= 100.0 { format!("{v:.0} {name}") } else { format!("{v:.1} {name}") }
}

/// What counts as sound in the USB mix, and what the other channels stay below while nothing goes there.
const AUDIBLE: f32 = 0.005;
const SILENT: f32 = 1e-5;
/// Milliseconds of sound in the mix alone before that is worth telling.
const MIX_ALONE: u32 = 1000;

/// The master output at 96 kHz.
pub type Take = Arc<Vec<[f32; 2]>>;

/// What the panel shows at one moment.
#[derive(Clone, PartialEq)]
pub struct Frame {
    pub ms: u64,
    pub lcd: [[u8; 16]; 2],
    pub glyphs: [u8; 64],
    pub lcd_on: bool,
    pub cursor: Option<(usize, usize)>,
    pub digits: [u8; 4],
    pub leds: [u8; front::LEDS],
    pub paused: bool,
    /// Milliseconds of sound recorded so far, while recording.
    pub recording: Option<u64>,
    /// While there is sound, how much of the DSPs' work gets done, 0 to 1.
    pub quality: Option<f32>,
    /// Emulated seconds per second over the last moment.
    pub speed: f32,
    pub fault: Option<String>,
    /// Whether the memory has changes that are kept for the next run.
    pub kept: bool,
    /// Whether USB carries the mix but no drum on its own, because `USB Audio` is ASGN.
    pub mix_only: bool,
}

impl Default for Frame {
    fn default() -> Self {
        Frame {
            ms: 0,
            lcd: [[b' '; 16]; 2],
            glyphs: [0; 64],
            lcd_on: false,
            cursor: None,
            digits: [0; 4],
            leds: [0; front::LEDS],
            paused: false,
            recording: None,
            quality: None,
            speed: 0.0,
            fault: None,
            kept: false,
            mix_only: false,
        }
    }
}

impl Frame {
    pub fn text(&self) -> String {
        let row = |r: &[u8; 16]| r.iter().map(|&c| if (0x20..0x7f).contains(&c) { c as char } else { ' ' }).collect::<String>();
        format!("{} {}", row(&self.lcd[0]).trim(), row(&self.lcd[1]).trim())
    }
}

/// Facts about the run for the inspector; gathered a few times a second.
#[derive(Clone, Default)]
pub struct Details {
    pub cores: [String; 2],
    pub midi: VecDeque<(u64, String)>,
    pub midi_clocks: u64,
    /// The port that feeds MIDI IN, or why there is none, and the bytes it got.
    pub midi_port: String,
    pub midi_received: u64,
    pub notes: u64,
    /// Trigger pulses on each jack of `JACKS`, and the last one.
    pub triggers: [(u64, Option<Pulse>); JACKS.len()],
    /// What the simulated computer found, and how many MIDI events came to it over USB, clocks aside.
    pub usb: String,
    pub usb_events: u64,
    /// The loudest in EXT IN lately, 1 being full scale.
    pub ext_in: f32,
    /// The same for what other Mac programs play to it over USB, while that is on.
    pub from_mac: Option<f32>,
    /// The ports that join it to other Mac programs, or why there are none, and the bytes they sent.
    pub usb_ports: Vec<String>,
    pub usb_received: u64,
    pub console: Vec<String>,
    /// Registers used without a model: address, reads, writes, last value.
    pub unmodelled: Vec<(u32, u64, u64, u32)>,
    pub saved_blocks: usize,
    /// What is kept of those for the next run.
    pub keeping: String,
    /// Blocks of 512 bytes read from SD cards and written to them.
    pub card_blocks: [u64; 2],
    /// Voices of the recordings player started, and how many of them the sample dump lacks: those that
    /// play a stand-in, and those that are silent.
    pub recordings: [u64; 3],
    pub dspm: tr8s_emu::dsp::Dspm,
    /// Milliseconds of sound kept ready, and times that wasn't enough.
    pub sound: Option<(f32, u64)>,
    /// How the loudspeakers do beside USB, if they should play.
    pub beside: Option<String>,
}

/// Milliseconds without news for the LCD after which the firmware is done writing. It pauses for up to 2 in
/// the middle, and for 24 or more between one time and the next.
const QUIET: u32 = 5;
/// Milliseconds after which the LCD is shown even if the firmware is still writing.
const LONGEST_WRITE: u32 = 50;

/// The LCD as the firmware last left it. While playing, the firmware rewrites the whole screen many times a
/// second, and the cursor goes along with what it writes. That is too fast for a real LCD to show.
struct Screen {
    lcd: [[u8; 16]; 2],
    glyphs: [u8; 64],
    on: bool,
    cursor: Option<(usize, usize)>,
    /// Bytes the LCD has had, how long ago the last came, and how long ago the first that isn't shown yet.
    sent: u64,
    quiet: u32,
    behind: u32,
}

impl Screen {
    fn new(lcd: &Lcd) -> Self {
        Screen {
            lcd: [lcd.row(0), lcd.row(1)],
            glyphs: lcd.cgram,
            on: lcd.on,
            cursor: lcd.cursor_at(),
            sent: lcd.commands + lcd.writes,
            quiet: 0,
            behind: 0,
        }
    }

    /// Call every millisecond.
    fn step(&mut self, lcd: &Lcd, stopped: bool) {
        let sent = lcd.commands + lcd.writes;
        if sent == self.sent && self.behind == 0 {
            return;
        }
        self.quiet = if sent == self.sent { self.quiet + 1 } else { 0 };
        self.sent = sent;
        self.behind += 1;
        if self.quiet >= QUIET || self.behind >= LONGEST_WRITE || stopped {
            *self = Screen::new(lcd);
        }
    }
}

pub struct Runner {
    pub m: Machine,
    screen: Screen,
    paused: bool,
    speed: f32,
    releases: Vec<(u64, u8)>,
    pressed: Vec<(u8, u64)>,
    midi: MidiLog,
    midi_in: Timing<Vec<u8>>,
    midi_port: String,
    midi_received: u64,
    began: Instant,
    triggers: [(u64, Option<Pulse>); JACKS.len()],
    usb_events: u64,
    /// Sound from the Mac on its way to EXT IN.
    listening: Option<crate::input::Listening>,
    /// What other Mac programs play, on its way to USB.
    from_mac: Option<FromMac>,
    /// What joins USB to other Mac programs, or why nothing does.
    usb_ports: Result<UsbPorts, String>,
    /// The cable and bytes of MIDI on its way in.
    usb_in: Timing<(u8, Vec<u8>)>,
    usb_received: u64,
    /// Missing for pictures.
    sound_log: crate::log::Sound,
    tail: tr8s_emu::tail::Tail,
    log: Option<Log>,
    /// Missing if what the firmware writes is to be lost at the end.
    keeper: Option<Keeper>,
    /// Something to tell the user, until someone reads it.
    news: Option<String>,
    dump: Option<std::thread::JoinHandle<String>>,
    live: Option<Live>,
    /// Where sound goes, or went last.
    to: To,
    /// Milliseconds with sound in the USB mix since one of the other channels had any, or could have a drum's.
    mix_alone: u32,
    also: bool,
    /// Why there is no sound, until someone reads it.
    pub silent: Option<String>,
    recording: Option<Vec<[f32; 2]>>,
    /// The last recording, until someone collects it.
    pub take: Option<Take>,
}

#[derive(Default)]
struct MidiLog {
    status: u8,
    data: Vec<u8>,
    lines: VecDeque<(u64, String)>,
    clocks: u64,
    notes: u64,
}

impl MidiLog {
    fn push(&mut self, ms: u64, b: u8) {
        let mut line = None;
        match b {
            0xf8 => self.clocks += 1,
            0xfe => {}
            0xfa => line = Some("Start".into()),
            0xfb => line = Some("Continue".into()),
            0xfc => line = Some("Stop".into()),
            0x80.. => {
                self.status = b;
                self.data.clear();
            }
            _ => {
                self.data.push(b);
                let n = if matches!(self.status >> 4, 0xc | 0xd) { 1 } else { 2 };
                if self.status >= 0xf0 || self.data.len() < n {
                    return;
                }
                let ch = (self.status & 15) + 1;
                let d = std::mem::take(&mut self.data);
                line = Some(match self.status >> 4 {
                    9 if d[1] > 0 => {
                        self.notes += 1;
                        format!("Note {} on, velocity {}, channel {ch}", d[0], d[1])
                    }
                    // Note offs would only repeat the list of note ons.
                    8 | 9 => return,
                    0xb => format!("Control {} to {}, channel {ch}", d[0], d[1]),
                    0xc => format!("Program {}, channel {ch}", d[0] + 1),
                    s => format!("{s:X}x {d:02X?}"),
                });
            }
        }
        if let Some(line) = line {
            self.lines.push_back((ms, line));
            if self.lines.len() > MIDI_KEPT {
                self.lines.pop_front();
            }
        }
    }
}

impl Runner {
    pub fn new(media: &Media) -> Self {
        let dump = media.flash.as_ref().map(|f| f.to_vec());
        let flash = match &media.memory {
            Some(memory) => Some(memory.boot_flash(dump)),
            None => dump,
        };
        let mut m = Machine::new(&media.image, flash_for(&media.image, flash));
        if let Some(nor) = &media.nor {
            m.bus.io.nor.data = nor.to_vec();
        }
        if let Some(memory) = &media.memory {
            memory.put_samples(&mut m.bus.io.nor);
        }
        m.set_stand_ins(media.stand_ins.then_some(&media.image[..]));
        Runner {
            screen: Screen::new(&m.bus.io.lcd), m, paused: false, speed: 0.0, releases: vec![], pressed: vec![], midi: MidiLog::default(), midi_in: Timing::default(), midi_port: "none".into(), midi_received: 0, began: Instant::now(), triggers: Default::default(), usb_events: 0, listening: None, from_mac: None, usb_ports: Err("off".into()), usb_in: Timing::default(), usb_received: 0, log: None, sound_log: Default::default(), tail: Default::default(), keeper: None, news: None, dump: None, live: None, to: To::default(), mix_alone: 0, also: false, silent: None, recording: None, take: None
        }
    }

    pub fn ms(&self) -> u64 {
        self.m.now / (self.m.hz() / 1000)
    }

    fn press(&mut self, id: u8, down: bool) {
        self.m.button(id, down);
        let what = if down { "down" } else { "up" };
        self.note(|| format!("{what}:{}", front::button_name(id)));
    }

    fn note(&mut self, what: impl FnOnce() -> String) {
        let ms = self.ms();
        if let Some(log) = &mut self.log {
            log.control(ms, &what());
        }
    }

    pub fn apply(&mut self, command: Command) {
        match command {
            Command::Button(id, true) => {
                if let Some(i) = self.releases.iter().position(|r| r.1 == id) {
                    // Pressed again before the last press ended.
                    self.releases.remove(i);
                    self.press(id, false);
                }
                self.pressed.retain(|p| p.0 != id);
                self.pressed.push((id, self.ms()));
                self.press(id, true);
            }
            Command::Button(id, false) => {
                if let Some(i) = self.pressed.iter().position(|p| p.0 == id) {
                    let down = self.pressed.remove(i).1;
                    self.releases.push((down + MIN_HOLD, id));
                }
            }
            Command::Value(id, v) => {
                self.m.value(id, v);
                self.note(|| format!("knob:{id:02x}:{v}"));
            }
            Command::Encoder(id, by) => {
                self.m.encoder(id, by);
                self.note(|| format!("turn:{id}:{by}"));
            }
            Command::Pad(force) => {
                self.m.pad(force);
                self.note(|| format!("pad:{force}"));
            }
            // Nobody hears it while the clock is stopped.
            Command::Midi(at, bytes) if !self.paused => {
                let real = at.saturating_duration_since(self.began).as_secs_f64() * 1000.0;
                self.midi_in.push(real, self.ms() as f64, bytes);
            }
            Command::Midi(..) => {}
            Command::Card(slot) => {
                self.note(|| slot.as_ref().map_or("card:out".into(), |s| format!("card:in:{}", s.name)));
                self.m.insert_card(slot.map(|s| s.card));
            }
            Command::Pause(on) => {
                self.paused = on;
                // Nobody hears USB either while the clock is stopped.
                if let Ok(ports) = &self.usb_ports {
                    ports.received().for_each(drop);
                }
                if let Some(live) = &self.live {
                    live.rest(on);
                }
            }
            Command::ExtIn(plug) => {
                self.note(|| plug.as_ref().map_or("ext-in:out".into(), Plug::note));
                self.m.bus.io.dsp.audio.ext_in.unplug();
                self.listening = None;
                match plug {
                    Some(Plug::File { sound, .. }) => self.m.play_ext_in(sound, true),
                    Some(Plug::Live(live)) => self.listening = Some(live),
                    None => {}
                }
            }
            Command::Dump(path) => {
                let data = self.m.bus.io.qspi.flash.data.clone();
                self.dump = Some(std::thread::spawn(move || {
                    let name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
                    match tr8s_emu::memory::replace(&path, &data) {
                        Ok(()) => format!("Saved all of the memory as {name}."),
                        Err(e) => format!("Couldn't save {name}: {e}"),
                    }
                }));
            }
            Command::Quit => {}
            Command::Usb(on) => {
                self.m.usb_plug(on);
                self.usb_stream();
                self.note(|| format!("usb:{}", if on { "in" } else { "out" }));
            }
            Command::FromMac(from) => {
                self.note(|| format!("usb-from-mac:{}", if from.is_some() { "on" } else { "off" }));
                self.from_mac = from;
                self.m.bus.io.dsp.audio.usb.arriving.unplug();
                self.usb_stream();
            }
            Command::Sound(Some(to)) => {
                self.to = to;
                self.usb_stream();
                match Live::open(to) {
                    Ok(live) => self.play(live),
                    Err(e) => self.silent = Some(e),
                }
            }
            Command::Also(on) => {
                self.also = on;
                if let Some(live) = &mut self.live {
                    live.also(on);
                }
            }
            Command::Sound(None) => {
                self.live = None;
                self.m.bus.io.dsp.audio.on = false;
            }
            // Nobody may be waiting for the answer any more.
            Command::Look { space, at, length, reply } => drop(reply.send(self.look(&space, at, length))),
            Command::Poke { at, bytes, reply } => {
                let there = in_ram(at, bytes.len());
                if there.is_ok() {
                    (at..).zip(&bytes).for_each(|(at, &b)| self.m.bus.write8(at, b));
                    self.note(|| format!("poke:{at:08x}:{}", hex(&bytes)));
                }
                let _ = reply.send(there.map(|()| vec![]));
            }
            Command::Record(true) => self.recording = Some(vec![]),
            Command::Record(false) => self.take = self.recording.take().map(Arc::new).or(self.take.take()),
        }
    }

    fn look(&mut self, space: &str, at: u32, length: usize) -> Result<Vec<u8>, String> {
        let io = &self.m.bus.io;
        let flash = match space {
            "boot_flash" => &io.qspi.flash.data,
            "sample_flash" => &io.nor.data,
            _ => {
                in_ram(at, length)?;
                return Ok((at..).take(length).map(|at| self.m.bus.read8(at)).collect());
            }
        };
        let from = at as usize;
        flash.get(from..from + length).map(<[u8]>::to_vec).ok_or(format!("That goes beyond the {} there are.", bytes(flash.len() as u64)))
    }

    /// Has the simulated computer use USB audio only while other programs may be listening or playing.
    fn usb_stream(&mut self) {
        let on = self.to == To::Usb;
        self.m.usb_audio(if on || self.from_mac.is_some() { TO_COMPUTER } else { 0 });
        let usb = &mut self.m.bus.io.dsp.audio.usb;
        usb.record = on;
        usb.received.clear();
        self.mix_alone = 0;
    }

    pub fn play(&mut self, mut live: Live) {
        live.also(self.also);
        let dsp = &mut self.m.bus.io.dsp;
        dsp.set_live(true);
        // From the start: many patterns take one thread to its limit, and it would sound rough before help came.
        dsp.set_crew(Some(tr8s_emu::urgent));
        dsp.audio.on = true;
        dsp.audio.out.clear();
        self.live = Some(live);
        self.sound_log = Default::default();
    }

    #[cfg(test)]
    pub fn wants_sound(&self) -> bool {
        self.live.as_ref().is_some_and(Live::wants)
    }

    /// One step with its sound.
    pub fn sound_step(&mut self) {
        let start = Instant::now();
        let from = self.m.bus.io.dsp.audio.at;
        let pace = self.live.as_ref().map_or(1.0, Live::pace);
        self.m.bus.io.dsp.audio.pace = pace;
        self.step();
        self.m.run_dsps();
        let audio = &self.m.bus.io.dsp.audio;
        let due = (audio.at - from) as usize;
        let gains = self.tail.step(&self.m, audio.out.len(), due);
        let audio = &mut self.m.bus.io.dsp.audio;
        let made: Vec<_> = audio.out.drain(..).map(|s| [s[0], s[1]]).collect();
        let mut news = None;
        if let Some(live) = &mut self.live {
            let sound = live.take(&made, &audio.usb.received, due, start.elapsed(), gains);
            if let Some(kept) = &mut self.recording {
                kept.extend_from_slice(sound);
            }
            news = self.sound_log.step(made.len(), due, live.missed());
        }
        let heard = |channels: std::ops::Range<usize>, least: f32| audio.usb.received.iter().any(|s| s[channels.clone()].iter().any(|v| v.abs() > least));
        let (mix, others) = (heard(0..2, AUDIBLE), heard(2..TO_COMPUTER, SILENT));
        audio.usb.received.clear();
        if others || !self.m.usb_audio_is_assign() {
            self.mix_alone = 0;
        } else if mix {
            self.mix_alone += 1;
        }
        if let Some(news) = news {
            let ms = self.ms();
            self.note_line(&format!("SOUND {ms} {news}"));
        }
    }

    pub fn step(&mut self) {
        let now = self.ms();
        while let Some(i) = self.releases.iter().position(|r| r.0 <= now) {
            let id = self.releases.remove(i).1;
            self.press(id, false);
        }
        while let Some(bytes) = self.midi_in.due(now as f64) {
            self.m.midi_in(&bytes);
            self.midi_received += bytes.len() as u64;
            self.note(|| format!("midi:{}", hex(&bytes)));
        }
        if let Some(listening) = &mut self.listening {
            self.m.bus.io.dsp.audio.ext_in.arrive(listening.take());
        }
        if let Some(from) = &self.from_mac {
            self.m.bus.io.dsp.audio.usb.arriving.arrive(from.take());
        }
        self.usb_receive(now);
        let m = &mut self.m;
        m.run_ms(1);
        self.screen.step(&m.bus.io.lcd, m.stopped().is_some());
        for (at, b) in m.take_midi() {
            self.midi.push(at, b);
        }
        for pulse in m.take_triggers() {
            let jack = &mut self.triggers[pulse.jack];
            *jack = (jack.0 + 1, Some(pulse));
        }
        let sent = m.take_usb_timed();
        self.usb_events += sent.iter().filter(|e| !matches!(e.2[..], [0xf8] | [0xfe])).count() as u64;
        if let Ok(ports) = &mut self.usb_ports {
            ports.follow(self.m.bus.io.usb.host.device());
            ports.send(&sent);
        }
    }

    /// Passes on what other Mac programs sent to the USB ports.
    fn usb_receive(&mut self, now: u64) {
        let Ok(ports) = &self.usb_ports else { return };
        for (at, cable, bytes) in ports.received() {
            let real = at.saturating_duration_since(self.began).as_secs_f64() * 1000.0;
            self.usb_in.push(real, now as f64, (cable, bytes));
        }
        while let Some((cable, bytes)) = self.usb_in.due(now as f64) {
            self.m.usb_send(cable, &bytes);
            self.usb_received += bytes.len() as u64;
            self.note(|| format!("usb-midi:{}:{cable}", hex(&bytes)));
        }
    }

    /// Lets the keeper save what the firmware has written.
    fn keep(&mut self) {
        let ms = self.ms();
        if let Some(keeper) = &mut self.keeper
            && let Some(news) = keeper.look(&mut self.m, ms)
        {
            self.note_line(&format!("MEMORY {ms} {news}"));
            self.news = Some(news);
        }
        if self.dump.as_ref().is_some_and(|d| d.is_finished()) {
            self.news = self.dump.take().and_then(|d| d.join().ok());
        }
    }

    fn note_line(&mut self, line: &str) {
        if let Some(log) = &mut self.log {
            log.line(line);
        }
    }

    /// Saves what is left, first letting the firmware end what it is writing.
    fn finish(&mut self) {
        self.live = None;
        self.m.bus.io.dsp.audio.on = false;
        if let Some(mut keeper) = self.keeper.take() {
            let done = keeper.finish(self, |r| &mut r.m, |r| {
                r.step();
                r.ms()
            });
            if let Err(why) = done {
                let ms = self.ms();
                self.note_line(&format!("MEMORY {ms} not saved: {why}"));
            }
        }
        if let Some(dump) = self.dump.take() {
            let _ = dump.join();
        }
        let end = format!("END {}", self.ms());
        self.note_line(&end);
    }

    pub fn run_until(&mut self, ms: u64) {
        while self.ms() < ms && self.m.stopped().is_none() {
            self.step();
        }
    }

    pub fn frame(&self) -> Frame {
        let io = &self.m.bus.io;
        Frame {
            ms: self.ms(),
            lcd: self.screen.lcd,
            glyphs: self.screen.glyphs,
            lcd_on: self.screen.on,
            cursor: self.screen.cursor,
            digits: io.panel.display(self.m.now),
            leds: std::array::from_fn(|n| self.m.led(n as u8)),
            paused: self.paused,
            recording: self.recording.as_ref().map(|r| r.len() as u64 * 10 / tr8s_emu::dsp::SAMPLE_HZ * 100),
            // In steps of 5%, so that small changes aren't news.
            quality: self.live.as_ref().map(|l| (l.quality() * 20.0).round() / 20.0),
            speed: self.speed,
            kept: self.keeper.as_ref().is_some_and(|k| !k.memory().is_empty()),
            mix_only: self.mix_alone >= MIX_ALONE,
            fault: self.m.stopped().map(|(core, why)| format!("Core {core} stopped: {why:x?}")).or_else(|| io.dsp.audio.cores.iter().find_map(|c| c.fault.clone())),
        }
    }

    fn usb(&self) -> String {
        let host = &self.m.bus.io.usb.host;
        match (host.plugged(), host.device(), &host.failure) {
            (false, ..) => "Not connected".into(),
            (_, Some(d), _) => format!("{} {}", d.maker_name, d.name),
            (_, _, Some(_)) => "Failed".into(),
            _ => "Connecting".into(),
        }
    }

    /// Lets other Mac programs use the device's USB MIDI, whenever USB is connected.
    pub fn open_usb_ports(&mut self) {
        self.usb_ports = UsbPorts::new();
    }

    #[cfg(test)]
    pub fn usb_port_ids(&self) -> Vec<(u32, u32)> {
        self.usb_ports.as_ref().map_or(vec![], UsbPorts::ids)
    }

    fn usb_port_names(&self) -> Vec<String> {
        match &self.usb_ports {
            Err(why) | Ok(UsbPorts { failure: Some(why), .. }) => vec![format!("none: {why}")],
            Ok(ports) if ports.names().is_empty() => vec!["none".into()],
            Ok(ports) => ports.names().to_vec(),
        }
    }

    pub fn details(&self) -> Details {
        let m = &self.m;
        Details {
            cores: std::array::from_fn(|i| {
                let c = &m.cpu[i];
                if c.held_in_reset {
                    "Held in reset".into()
                } else if c.sleeping {
                    "Idle, waiting for an interrupt".into()
                } else {
                    format!("Running at {:08X}", c.pc)
                }
            }),
            midi: self.midi.lines.clone(),
            midi_clocks: self.midi.clocks,
            midi_port: self.midi_port.clone(),
            midi_received: self.midi_received,
            notes: self.midi.notes,
            triggers: self.triggers,
            usb: self.usb(),
            usb_events: self.usb_events,
            ext_in: m.bus.io.dsp.audio.ext_in.peak,
            from_mac: self.from_mac.as_ref().map(|_| m.bus.io.dsp.audio.usb.arriving.peak),
            usb_ports: self.usb_port_names(),
            usb_received: self.usb_received,
            console: m.core1_console(),
            unmodelled: m.bus.io.seen().map(|(a, s)| (a, s.reads, s.writes, s.last)).collect(),
            beside: self.live.as_ref().and_then(Live::beside).map(|b| match &b.failure {
                _ if b.playing() => "Playing too".into(),
                Some(why) => format!("Can't play: {why}"),
                None => "Opening".into(),
            }),
            sound: self.live.as_ref().map(|l| (l.ahead(), l.missed())),
            card_blocks: [m.bus.io.sd.blocks_read, m.bus.io.sd.blocks_written],
            saved_blocks: m.bus.io.qspi.flash.dirty.len(),
            keeping: self.keeper.as_ref().map_or("Nothing: changes are lost".into(), Keeper::about),
            dspm: m.bus.io.dsp.dspm,
            recordings: [m.bus.io.dsp.audio.player.started, m.bus.io.dsp.audio.player.stood_in, m.bus.io.dsp.audio.player.missing],
        }
    }
}

/// The files a run starts from. The emulator only ever works on copies.
#[derive(Clone)]
pub struct Media {
    pub image: Arc<Vec<u8>>,
    pub flash: Option<Arc<Vec<u8>>>,
    pub nor: Option<Arc<Vec<u8>>>,
    /// What the firmware wrote in earlier runs.
    pub memory: Option<Memory>,
    /// Whether made-up sounds play for recordings the sample dump lacks.
    pub stand_ins: bool,
    /// Whether the image is v3.00, which the emulator is made for.
    pub known: bool,
    /// Whether it is libre-tr8s's diagnostic firmware.
    pub usbdiag: bool,
}

pub const FLASH_SIZE: usize = tr8s_emu::machine::FLASH_SIZE;

impl Media {
    /// Takes a main image, or an update such as libre-tr8s's usbdiag.
    pub fn firmware(file: Vec<u8>) -> Result<Media, String> {
        let image = tr8s_emu::firmware::image(file)?;
        let known = tr8s_emu::machine::sha256(&image) == V300_SHA256;
        let usbdiag = image.windows(8).any(|w| w == b"usbdiag ");
        Ok(Media {
            image: Arc::new(image), flash: None, nor: None, memory: None, stand_ins: true, known, usbdiag
        })
    }
}

#[derive(Default)]
struct Shared {
    frame: Frame,
    details: Details,
    pub take: Option<Take>,
    pub silent: Option<String>,
    news: Option<String>,
}

/// A machine running on its own thread. Dropping it saves the memory and waits for the thread to end.
pub struct Engine {
    commands: Sender<Command>,
    shared: Arc<Mutex<Shared>>,
    /// Here and not with the machine, as it holds a sender that would keep the thread going.
    _midi: Option<Port>,
    thread: Option<std::thread::JoinHandle<()>>,
}

impl Drop for Engine {
    fn drop(&mut self) {
        let _ = self.commands.send(Command::Quit);
        if let Some(thread) = self.thread.take() {
            // The next run reads what this one saves.
            let _ = thread.join();
        }
    }
}

impl Engine {
    pub fn start(media: Media, keeper: Option<Keeper>, wake: impl Fn() + Send + 'static) -> Engine {
        let (commands, rx) = channel();
        let shared = Arc::new(Mutex::new(Shared::default()));
        let out = shared.clone();
        let to = commands.clone();
        // Tests run several at once and shouldn't show up in other programs.
        let port = if cfg!(test) { Err("off in tests".into()) } else { Port::open(midi::NAME, move |at, bytes| drop(to.send(Command::Midi(at, bytes)))) };
        let about_port = port.as_ref().map_or_else(|e| format!("none: {e}"), |_| midi::NAME.into());
        let thread = std::thread::Builder::new().name("firmware".into()).spawn(move || {
            let mut runner = Runner::new(&media);
            runner.midi_port = about_port;
            if !cfg!(test) {
                runner.open_usb_ports();
            }
            let of = |d: &Option<Arc<Vec<u8>>>| d.as_ref().map_or("none".into(), |d| tr8s_emu::machine::sha256(d));
            let changes = media.memory.as_ref().map_or(0, |m| m.size() >> 10);
            runner.log = Some(Log::start(&format!("firmware {} flash {} nor {} kept {changes} KB app {}", tr8s_emu::machine::sha256(&media.image), of(&media.flash), of(&media.nor), crate::VERSION)));
            runner.keeper = keeper;
            run(runner, rx, out, wake)
        }).expect("start a thread");
        Engine { commands, shared, _midi: port.ok(), thread: Some(thread) }
    }

    pub fn send(&self, command: Command) {
        // The thread only ends when this is dropped.
        let _ = self.commands.send(command);
    }

    pub fn frame(&self) -> Frame {
        self.shared.lock().unwrap().frame.clone()
    }

    /// A finished recording, once.
    pub fn take(&self) -> Option<Take> {
        self.shared.lock().unwrap().take.take()
    }

    /// Why there is no sound, once.
    pub fn silent(&self) -> Option<String> {
        self.shared.lock().unwrap().silent.take()
    }

    /// Something to tell the user, once.
    pub fn news(&self) -> Option<String> {
        self.shared.lock().unwrap().news.take()
    }

    pub fn details(&self) -> Details {
        self.shared.lock().unwrap().details.clone()
    }
}

/// A device that has taken no sound for this long no longer sets the pace.
const STALLED: Duration = Duration::from_millis(150);

fn run(mut r: Runner, commands: Receiver<Command>, shared: Arc<Mutex<Shared>>, wake: impl Fn()) {
    // Emulated time follows the wall clock from this pair of moments.
    let (mut from, mut from_ms) = (Instant::now(), r.ms());
    let (mut measured, mut measured_ms) = (Instant::now(), r.ms());
    let mut detailed = Instant::now() - Duration::from_secs(1);
    let mut shown = Frame::default();
    let mut awake = crate::awake::Awake::default();
    // The audio device sets the pace while it takes sound; this notices when it stops.
    let mut playing = (0, Instant::now());
    let mut asked = Instant::now();
    tr8s_emu::urgent();
    let mut busy = 0;
    let mut rested = Instant::now();
    loop {
        loop {
            match commands.try_recv() {
                Ok(Command::Quit) => return r.finish(),
                Ok(c) => r.apply(c),
                Err(std::sync::mpsc::TryRecvError::Empty) => break,
                Err(std::sync::mpsc::TryRecvError::Disconnected) => return r.finish(),
            }
        }
        if r.paused || r.live.is_none() {
            playing.1 = Instant::now();
        }
        if r.paused {
            // Buttons let go while the clock is stopped must not stay stuck.
            (from, from_ms) = (Instant::now(), r.ms());
        } else if let Some(live) = &r.live {
            if live.played() != playing.0 {
                playing = (live.played(), Instant::now());
            }
            if live.lost() {
                // The Mac slept, or stood still for a second.
                live.skip();
            }
            let stalled = playing.1.elapsed();
            if stalled > Duration::from_millis(500) && asked.elapsed() > Duration::from_millis(500) {
                // Probably another output was chosen or unplugged. Ask for the one there is now.
                asked = Instant::now();
                r.apply(Command::Sound(Some(r.to)));
                if r.silent.is_some() {
                    r.apply(Command::Sound(None));
                }
                // A new one starts from none, which isn't a sign that it plays.
                playing.0 = r.live.as_ref().map_or(0, Live::played);
            } else if stalled > STALLED {
                // A Bluetooth headset can take ten seconds to start. Until then the clock sets the pace, or
                // everything would stand still.
                let due = from_ms + from.elapsed().as_millis() as u64;
                if due > r.ms() + 100 {
                    (from, from_ms) = (Instant::now(), r.ms());
                }
                if due > r.ms() {
                    live.hold(due - r.ms() - 1);
                    r.sound_step();
                    busy += 1;
                } else {
                    busy = 0;
                }
            } else {
                if live.wants() {
                    r.sound_step();
                    busy += 1;
                } else {
                    busy = 0;
                }
                (from, from_ms) = (Instant::now(), r.ms());
            }
        } else {
            busy = 0;
            let due = from_ms + from.elapsed().as_millis() as u64;
            if due > r.ms() + 100 {
                // Too far behind to catch up: carry on from here instead.
                (from, from_ms) = (Instant::now(), r.ms());
                r.run_until(from_ms + 20);
            } else {
                r.run_until(due);
            }
        }
        r.keep();
        if measured.elapsed() > Duration::from_millis(500) {
            r.speed = (r.ms() - measured_ms) as f32 / measured.elapsed().as_millis() as f32;
            (measured, measured_ms) = (Instant::now(), r.ms());
        }
        // macOS takes the priority away from real-time threads that never pause, for seconds at a time.
        // This matters while the firmware starts, which needs all the time there is.
        if busy > 0 && rested.elapsed() > Duration::from_millis(10) {
            std::thread::sleep(Duration::from_micros(200));
            rested = Instant::now();
        }
        // Behind with the sound: show things every few steps only.
        if busy % 4 != 0 {
            continue;
        }
        let frame = r.frame();
        awake.look(&frame);
        let news = Frame { ms: shown.ms, speed: shown.speed, ..frame.clone() } != shown;
        if news {
            let ms = frame.ms;
            if let Some(log) = &mut r.log {
                if frame.text() != shown.text() {
                    log.line(&format!("SCREEN {ms} {}", frame.text()));
                }
                if frame.fault != shown.fault {
                    log.line(&format!("FAULT {ms} {}", frame.fault.as_deref().unwrap_or("none")));
                }
            }
        }
        let details = detailed.elapsed() > Duration::from_millis(250);
        if news || details || r.take.is_some() || r.silent.is_some() || r.news.is_some() {
            let mut s = shared.lock().unwrap();
            if let Some(take) = r.take.take() {
                s.take = Some(take);
            }
            if let Some(why) = r.silent.take() {
                s.silent = Some(why);
            }
            if let Some(news) = r.news.take() {
                s.news = Some(news);
            }
            s.frame = frame.clone();
            if details {
                s.details = r.details();
                detailed = Instant::now();
            }
            drop(s);
            shown = frame;
            wake();
        }
        if busy == 0 {
            std::thread::sleep(Duration::from_micros(match () {
                _ if r.paused => 15_000,
                _ if r.live.is_some() => 500,
                _ => 2_000,
            }));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;

    /// As when a Bluetooth headset becomes the output and takes ten seconds to get ready.
    #[test]
    fn an_output_that_takes_no_sound_stops_nothing_else() {
        let Some(image) = crate::tests::image() else { return };
        let engine = Engine::start(Media::firmware(std::fs::read(image).unwrap()).unwrap(), None, || ());
        let until = |what: &dyn Fn(&Frame) -> bool| {
            let start = Instant::now();
            while !what(&engine.frame()) {
                assert!(start.elapsed() < Duration::from_secs(15), "at {} ms: {}", engine.frame().ms, engine.frame().text());
                std::thread::sleep(Duration::from_millis(2));
            }
        };
        let tap = |id| [true, false].map(|down| {
            engine.send(Command::Button(id, down));
            std::thread::sleep(Duration::from_millis(60));
        });
        let Some(front::Led::Rgb(_, green, _)) = front::button_led(front::START) else { unreachable!() };
        engine.send(Command::Sound(Some(crate::live::To::Speakers)));
        until(&|f| f.ms > 5000);

        engine.send(Command::Sound(Some(crate::live::To::Stuck)));
        std::thread::sleep(Duration::from_millis(300));
        // Long enough for it to ask for the output again a few times.
        let (from, start) = (engine.frame().ms, Instant::now());
        tap(front::START);
        engine.send(Command::Record(true));
        let (mut dark, mut last, mut longest) = (0, (from, Instant::now()), Duration::ZERO);
        while start.elapsed() < Duration::from_secs(3) {
            let f = engine.frame();
            if f.ms != last.0 {
                longest = longest.max(last.1.elapsed());
                last = (f.ms, Instant::now());
            }
            dark += (start.elapsed() > Duration::from_secs(1) && f.leds[green as usize] == 0) as u32;
            std::thread::sleep(Duration::from_millis(2));
        }
        let ran = engine.frame().ms - from;
        assert!((2600..3400).contains(&ran), "{ran} ms in 3 s");
        assert!(longest < Duration::from_millis(400), "stood still for {longest:?}");
        assert_eq!(dark, 0, "it plays, so START stays lit");

        // The recording has all of it, and the next output that works sets the pace again.
        engine.send(Command::Record(false));
        engine.send(Command::Sound(Some(crate::live::To::Speakers)));
        let start = Instant::now();
        let take = loop {
            if let Some(take) = engine.take() { break take }
            assert!(start.elapsed() < Duration::from_secs(5));
            std::thread::sleep(Duration::from_millis(2));
        };
        let recorded = take.len() as u64 * 1000 / tr8s_emu::dsp::SAMPLE_HZ;
        assert!((2300..3400).contains(&recorded), "{recorded} ms recorded");
        let (from, start) = (engine.frame().ms, Instant::now());
        until(&|f| f.ms > from + 1500);
        assert!((1200..2200).contains(&start.elapsed().as_millis()), "{:?} for 1500 ms", start.elapsed());
    }

    /// These screens have one place for the cursor, which the firmware moves while it writes.
    #[test]
    fn the_cursor_stays_put_while_a_pattern_plays() {
        let read = |n| crate::tests::local(n).map(|p| Arc::new(std::fs::read(p).unwrap()));
        let (Some(image), Some(flash)) = (read("firmware.bin"), read("boot-flash.bin")) else { return };
        let mut media = Media::firmware(image.to_vec()).unwrap();
        media.flash = Some(flash);
        let tap = |r: &mut Runner, id| {
            for down in [true, false] {
                r.apply(Command::Button(id, down));
                r.run_until(r.ms() + 60);
            }
        };
        let screens = [front::PTN_SELECT, front::KIT, front::INST, front::SAMPLE];
        std::thread::scope(|s| {
            for screen in screens {
                let (media, tap) = (&media, &tap);
                s.spawn(move || {
                    let mut r = Runner::new(media);
                    r.run_until(4000);
                    tap(&mut r, front::START);
                    tap(&mut r, screen);
                    r.run_until(r.ms() + 500);
                    let (mut raw, mut shown) = (BTreeSet::new(), BTreeSet::new());
                    for _ in 0..3000 {
                        r.step();
                        raw.extend(r.m.bus.io.lcd.cursor_at());
                        shown.extend(r.frame().cursor);
                    }
                    assert!(raw.len() > 1, "{screen:x?} no longer shows what this is about: {raw:?}");
                    assert_eq!(shown.len(), 1, "{screen:x?} {}: {shown:?}", r.frame().text());
                });
            }
        });
    }
}
