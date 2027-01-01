//! The BMC's DSP cluster as the ARM cores see it: 0x41100000 to 0x419FFFFF.
//!
//! Block layout follows roland-plugout-reveng's SYSTEM-8 notes (same chip). See
//! docs/hardware.md for what is confirmed.

mod classes;
mod crew;
mod decode;
mod delay;
mod exec;
pub mod ext_in;
mod live;
mod player;
mod side;
pub mod usb;
#[cfg(feature = "probe")]
pub(crate) mod shadow;
#[cfg_attr(not(all(target_arch = "aarch64", target_os = "macos")), path = "nojit.rs")]
mod jit;

use decode::{Op, raw, to_raw};
use crew::Crew;
use live::{Links, Round};
use player::Player;
use side::{Side, Words};
use crate::io::triggers::Assign;
use exec::{COMMON, Core, DSPS, Outbox, Shared, quant, trade};

pub const BASE: u32 = 0x4110_0000;
pub const END: u32 = 0x41a0_0000;
/// Interrupt number of DSP event 0.
const EVENT_IRQ: usize = 57;
const EVENTS: usize = 30;
/// Envelope block n finishing a ramp or timer.
const EVENT_ENV: usize = 8;
/// A delay memory fill finishing.
const EVENT_FILL: usize = 23;
const ENV_BASE: u32 = 0x414a_0000;
/// Per-DSP registers (0x1000 apart) and program memory (0x100000 apart).
const CONTROL: u32 = 0x4110_4000;
const PROGRAM: u32 = 0x4148_0000;
/// DSPM's program, its loading port and its control word: the seventh, and outside
/// the pattern the other six follow.
const DSPM_PROGRAM: u32 = 0x4126_0000;
const DSPM_LOAD: u32 = 0x4110_2704;
const DSPM_CONTROL: u32 = 0x4110_2310;
/// Where core 1 would post a task for DSPM.
const DSPM_TASK: u32 = 0x4110_2320;
/// The same program memory through page maps that stay one to one. v3.00 reads its programs back here.
///
/// Confirmed by The Construct OS: it loads its programs only here, and reads them back to check. Guess: that the maps
/// may be ignored. Both firmwares set them one to one, so neither shows what another map would do.
const PROGRAM_PAGED: std::ops::Range<u32> = 0x36_0000..0x37_0000;
/// Counts samples down, as delay addresses move.
///
/// Confirmed by The Construct OS: it makes `(last - now) & 0x7fffff` samples of sound at a time, so the count goes down
/// by one a sample and has 23 bits. v3.00 isn't known to read it. Guess: where it starts, and that the bits above are 0.
const POSITION: u32 = 0x30;
pub const SAMPLE_HZ: u64 = 96_000;

/// How long live sound runs at full pace after a note starts, 5 ms. The programs take 4 to be heard.
const HURRY: u64 = 480;

/// How far live DSPs may fall behind the ARM cores while those leave them alone: 1 ms.
const LAZY: u64 = SAMPLE_HZ / 1000;

/// Ramp lengths in milliseconds by code, measured on a SYSTEM-1 to about 1%.
const RAMP_MS: [u32; 16] = [4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 48, 56, 64, 72, 80, 96];

#[derive(Clone, Copy)]
struct Running {
    /// Word index of the entry.
    at: usize,
    dsp: usize,
    from: f32,
    start: u64,
    samples: u64,
    timer: bool,
    interrupt: bool,
}

/// What the firmware has asked of DSPM, the seventh DSP. The emulator doesn't run it: v3.00 gives it a
/// program that does nothing, and only a developer page can post it a task. This shows any other use.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Dspm {
    /// Whether it was switched on.
    pub on: bool,
    /// Whether the program it was switched on with does anything we know of or can't read.
    pub busy: bool,
    /// Tasks posted to it, none of them carried out.
    pub tasks: u64,
}

/// The six DSPs and their data memory.
pub struct Audio {
    /// Whether to run the programs. Off, the cluster is only memory, and far cheaper.
    pub on: bool,
    live: bool,
    /// The share of samples to run while live, up to 1. One always runs between writes at different samples,
    /// so that the programs see every trigger.
    pub pace: f64,
    /// Until when every sample runs whatever the pace, because a note has just started.
    hurry: u64,
    /// The last data word set to something, and when: core 1 starts a note by clearing it again a
    /// sample later.
    set: (u32, u64),
    /// Samples owed, or run ahead if negative.
    owed: f64,
    /// Samples run while live.
    ran: u64,
    /// The samples of machine time to run next.
    times: Vec<u64>,
    /// The registers as the DSPs know them.
    side: Side,
    links: Links,
    /// Threads that help while live.
    crew: Option<Crew>,
    pub player: Player,
    /// The EXT IN sockets.
    pub ext_in: ext_in::ExtIn,
    pub cores: Vec<Core>,
    shared: Vec<Shared>,
    /// The bank 3 words that the last two DSPs have in common, as they were after the last sample.
    common: [f64; COMMON],
    /// What each DSP sent in the last two samples, by turns.
    sent: Vec<[Outbox; 2]>,
    /// Words the last DSPs hand to the converters, one array per sample: MIX OUT at 0x6080 and
    /// 0x6081, then ASSIGN OUT 1 to 6 in the pairs at 0x6090, 0x60a0 and 0x60b0.
    pub out: Vec<[f32; 8]>,
    /// Trigger pulses on the ASSIGN OUT jacks, which are the last six of those words.
    pub triggers: Assign,
    /// Sound on its way to a computer and from it.
    pub usb: usb::Stream,
    /// Samples of machine time dealt with so far.
    pub at: u64,
    /// Bank 0 or 1 words to record: DSP, bank, address as the program writes it.
    pub probes: Vec<(usize, usize, usize)>,
    pub probed: Vec<Vec<f32>>,
}

impl Audio {
    /// Whether a note has just started, at most 5 ms ago.
    pub fn note(&self) -> bool {
        self.at < self.hurry
    }
}

/// The whole cluster: the programs with their data, and the registers that control them.
pub struct Dsp {
    pub audio: Box<Audio>,
    /// The window that the ARM cores see, from 0x41100000.
    pub mem: Words,
    pub dspm: Dspm,
    /// Ramps and timers under way, and the sample when the first is over.
    running: Vec<Running>,
    due: u64,
    /// Event status words; reading then writing zero acknowledges one.
    events: [u32; EVENTS],
    /// Samples since power-on.
    pub sample: u64,
    pub cycles_per_sample: u64,
    pub writes: u64,
    /// How much of the sample store is known.
    store: usize,
    /// Every write as sample, address and value, when asked for.
    pub log: Option<Vec<(u64, u32, u32)>>,
}

/// What a pair of DSPs needs of the registers for a sample.
struct Batch<'a> {
    mem: &'a Words,
    running: &'a [Running],
}

impl Batch<'_> {
    /// One DSP's share of a sample, once it has received what the others sent before.
    fn sample(&self, at: u64, n: usize, core: &mut Core, shared: &mut Shared) {
        shared.out.clear();
        for r in self.running.iter().filter(|r| !r.timer && r.dsp == n) {
            let to = f32::from_bits(self.mem.get(r.at + 3));
            let part = ((at - r.start.min(at)) as f32 / r.samples.max(1) as f32).min(1.0);
            core.params[param(n, r.at)] = quant((r.from + (to - r.from) * part) as f64);
        }
        let control = word(CONTROL + (n as u32) * 0x1000);
        if self.mem.get(control + 0x310 / 4) >> 28 != 3 {
            return;
        }
        let program = word(PROGRAM + ((n as u32) << 20));
        let fetch = |h: usize| (self.mem.get(program + (h >> 1 & 0x3fff)) >> (16 * (!h & 1))) as u16;
        core.sample(shared, &fetch, self.mem.get(control + 0x318 / 4));
    }
}

/// What the last two DSPs leave for the converters, once they have traded.
fn heard(last: &Shared) -> [f32; 8] {
    [0x80, 0x81, 0x90, 0x91, 0xa0, 0xa1, 0xb0, 0xb1].map(|i| last.io[i] as f32)
}

/// What the converters give for the EXT IN sockets.
fn plug(shared: &mut Shared, sound: ext_in::Frame) {
    for (word, v) in shared.io[ext_in::WORD..].iter_mut().zip(sound) {
        *word = quant(v as f64);
    }
}

/// An address in one of the six program windows with page maps, as the same word's address without them.
fn unpaged(a: u32) -> u32 {
    let off = a - BASE;
    let paged = off >= 0x30_0000 && PROGRAM_PAGED.contains(&(0x30_0000 | off & 0xf_ffff));
    if paged { a + PROGRAM - (BASE + PROGRAM_PAGED.start) } else { a }
}

fn word(a: u32) -> usize {
    ((a - BASE) / 4) as usize
}

/// A partial word is written left-aligned to the selected DSP port.
/// DSPM has its own program window and no channel in the audio core array.
fn program_port_base(data: u32) -> Option<u32> {
    match data {
        DSPM_LOAD => Some(DSPM_PROGRAM),
        CONTROL..0x4110_a000 if matches!(data & 0xfff, 0x404 | 0x704) => {
            Some(PROGRAM + (((data - CONTROL) >> 12) << 20))
        }
        _ => None,
    }
}

/// Writes 1 to 4 bytes through a DSP's port into the program at `base`. The word before the port's has said how many
/// and where. Tells `changed` each halfword that is different now.
fn patch(mem: &Words, base: u32, port: u32, v: u32, mut changed: impl FnMut(usize)) {
    let command = mem.get(word(port) - 1);
    // The +404 port takes a float immediate, +704 takes raw program bytes.
    let v = if port & 0xfff == 0x404 { to_raw(f32::from_bits(v) as f64) } else { v };
    for i in 0..(command >> 28).min(4) {
        let at = (command + i) & 0xffff;
        let (w, sh) = (word(base) + at as usize / 4, 24 - 8 * (at & 3));
        let old = mem.get(w);
        let new = old & !(0xff << sh) | (v >> (24 - 8 * i) & 0xff) << sh;
        if new != old {
            mem.set(w, new);
            changed(at as usize / 2);
        }
    }
}

/// Where an address lands in the DSPs' own data memory: the DSP, its bank, the word there and the number
/// format of that window.
struct Place {
    dsp: usize,
    bank: u8,
    at: usize,
    view: u32,
}

impl Place {
    fn of<'a>(&self, core: &'a mut Core) -> &'a mut f64 {
        match self.bank {
            0 => &mut core.bank0[self.at],
            5 => &mut core.bank5[self.at],
            _ => &mut core.params[self.at],
        }
    }
}

fn data_place(a: u32) -> Option<Place> {
    let off = a - BASE;
    if let 0x14000..0x2c000 = off {
        let view = off >> 12 & 3;
        return (view < 3).then_some(Place { dsp: (off as usize >> 14) - 5, bank: 5, at: (off as usize & 0xfff) / 4, view });
    }
    let dsp = (off.checked_sub(0x30_0000)? >> 20) as usize;
    match off & 0xf_ffff {
        _ if dsp >= DSPS => None,
        o @ 0..0x6000 => Some(Place { dsp, bank: 0, at: (o as usize & 0x1fff) / 4 & 0x7ff, view: o >> 13 }),
        o @ 0xa_0000..0xa_8000 if o & 15 == 0 => Some(Place { dsp, bank: 6, at: (o as usize & 0x7fff) / 16, view: 0 }),
        _ => None,
    }
}

/// The DSP and offset of an envelope register.
fn env_entry(a: u32) -> Option<(usize, u32)> {
    let n = a.wrapping_sub(ENV_BASE) >> 20;
    (n < 6 && a - ENV_BASE - (n << 20) < 0x8000).then_some((n as usize, a & 15))
}

/// Which word of its DSP's bank 6 an envelope sets.
fn param(dsp: usize, at: usize) -> usize {
    (at - word(ENV_BASE + ((dsp as u32) << 20))) / 4
}

/// An envelope entry's target was written: +0 value, +8 control, +0xC target. Gives its number if it is over at once.
fn arm(mem: &Words, running: &mut Vec<Running>, dsp: usize, at: usize, sample: u64, from: f32) -> Option<usize> {
    running.retain(|r| r.at != at);
    let control = mem.get(at + 2);
    let (samples, timer) = duration(control, f32::from_bits(mem.get(at + 3)));
    running.push(Running { at, dsp, from, start: sample, samples, timer, interrupt: control >> 24 & 1 == 1 });
    (samples == 0).then(|| running.len() - 1)
}

/// Ends an envelope.
fn done(mem: &Words, running: &mut Vec<Running>, i: usize) -> Running {
    let r = running.swap_remove(i);
    if !r.timer {
        mem.set(r.at, mem.get(r.at + 3));
    }
    // The done state the firmware tests for.
    mem.set(r.at + 2, mem.get(r.at + 2) & !(7 << 25) | 6 << 25);
    r
}

fn encode_data(value: f64, view: u32) -> u32 {
    match view {
        0 => (value as f32).to_bits(),
        1 => (value * 2_147_483_648.0) as i32 as u32,
        _ => to_raw(value),
    }
}

fn decode_data(v: u32, view: u32) -> f64 {
    match view {
        0 => quant(f32::from_bits(v) as f64),
        1 => quant(v as i32 as f64 / 2_147_483_648.0),
        _ => raw(v),
    }
}

fn duration(control: u32, target: f32) -> (u64, bool) {
    match control >> 26 & 3 {
        // A timer counts samples. The target is the count times 2^-24.
        1 => ((target * 16_777_216.0) as u64, true),
        2 => (RAMP_MS[(control >> 20 & 15) as usize] as u64 * SAMPLE_HZ / 1000, false),
        _ => (0, false),
    }
}

impl Dsp {
    pub fn new(cpu_hz: u64) -> Self {
        Dsp {
            audio: Box::new(Audio {
                on: false,
                live: false,
                pace: 1.0,
                hurry: 0,
                set: (0, 0),
                owed: 0.0,
                ran: 0,
                times: vec![],
                side: Side::new(word(END)),
                links: Links::new(),
                crew: None,
                player: Player::default(),
                ext_in: Default::default(),
                cores: (0..DSPS).map(Core::new).collect(),
                shared: (0..DSPS).map(|_| Shared::new()).collect(),
                common: [0.0; COMMON],
                sent: (0..DSPS).map(|_| Default::default()).collect(),
                out: vec![],
                triggers: Assign::default(),
                usb: Default::default(),
                at: 0,
                probes: vec![],
                probed: vec![],
            }),
            mem: Words::new(word(END)),
            dspm: Dspm::default(),
            running: vec![],
            due: u64::MAX,
            events: [0; EVENTS],
            sample: 0,
            cycles_per_sample: cpu_hz / SAMPLE_HZ,
            writes: 0,
            store: 0,
            log: None,
        }
    }

    /// Trades exactness in the last bits for speed.
    pub fn set_live(&mut self, live: bool) {
        let audio = &mut *self.audio;
        if live == audio.live || audio.cores.iter().any(|c| c.jit.is_none()) {
            return;
        }
        audio.live = live;
        for n in 0..DSPS {
            // A pair shares the first one's window while live, and gets its own copies back after.
            let (first, second) = (n & !1, n | 1);
            if n == first && !live {
                let copy = audio.shared[first].pair.clone();
                audio.shared[second].pair.copy_from_slice(&copy);
            }
            let window = audio.shared[first].pair.as_mut_ptr();
            let core = &mut audio.cores[n];
            core.window = if live { window } else { std::ptr::null_mut() };
            core.jit.as_mut().unwrap().set_live(live);
        }
    }

    /// Runs the DSPs on three threads while live, or on the caller's alone. `prepare` runs first on each
    /// new thread. The sound is the same.
    pub fn set_crew(&mut self, prepare: Option<fn()>) {
        self.audio.crew = prepare.and_then(Crew::new);
    }

    /// Runs the DSPs up to a sample and shows them all that was written until then.
    fn run_audio(&mut self, until: u64, store: &[u8]) {
        let audio = &mut *self.audio;
        // A look from outside may come with an older time.
        let until = until.max(audio.at);
        if audio.on && audio.at < until {
            if audio.live { audio.run_live(until, store, self.cycles_per_sample) } else { audio.run_exact(until, store, self.cycles_per_sample) }
        }
        audio.at = until;
        audio.reach(until, store.len());
        audio.side.clear();
    }

    /// Whether what is at an address depends on what the DSPs have done.
    pub fn is_theirs(&self, a: u32) -> bool {
        data_place(a).is_some()
    }

    /// Tells the DSPs at once what was just done, unless they may be behind.
    fn tell(&mut self) {
        if !(self.audio.live && self.audio.on) {
            self.audio.reach(self.sample, self.store);
            self.audio.side.clear();
        }
    }

    /// Has live DSPs do all samples up to now.
    pub fn catch_up(&mut self, store: &[u8]) {
        self.run_audio(self.sample, store);
    }
}

impl Audio {
    /// Tells the DSPs what was written before `sample`, and in it.
    fn reach(&mut self, sample: u64, store: usize) {
        let Side { mem, events, parts } = &mut self.side;
        for (pair, (part, cores)) in parts.iter_mut().zip(self.cores.chunks_mut(2)).enumerate() {
            part.reach(sample, pair, mem, events, cores, (pair == 0).then_some(&mut self.player), store);
        }
    }

    fn run_live(&mut self, until: u64, store: &[u8], cycles_per_sample: u64) {
        let due = until - self.at;
        let pace = if self.note() { 1.0 } else { self.pace };
        self.owed = (self.owed + due as f64 * pace).clamp(-64.0, due as f64);
        let count = (self.owed as u64).clamp(1, due);
        let mut times = std::mem::take(&mut self.times);
        times.clear();
        times.extend((0..count).map(|i| self.at + i * due / count));
        if count < due {
            times.extend(self.side.events.iter().map(|e| e.sample).filter(|t| (self.at..until).contains(t)));
            times.sort_unstable();
            times.dedup();
        }
        self.owed -= times.len() as f64;
        // Only this thread and the crew use what the round points to, and `run` waits for them.
        let crew = self.crew.take();
        let round = unsafe { Round::new(&times, store, self, cycles_per_sample) };
        crew::run(&round, crew.as_ref());
        self.crew = crew;
        self.ran += times.len() as u64;
        self.times = times;
    }

    fn run_exact(&mut self, until: u64, store: &[u8], cycles_per_sample: u64) {
        let audio = self;
        while audio.at < until {
            audio.reach(audio.at, store.len());
            audio.player.sample(&audio.side.mem, store, &audio.cores, &mut audio.shared);
            audio.usb.before(audio.at, &mut audio.shared[DSPS - 1].usb);
            plug(&mut audio.shared[ext_in::DSP], audio.ext_in.next(audio.at));
            for n in 0..DSPS {
                for (from, sent) in audio.sent.iter().enumerate() {
                    audio.shared[n].receive(n, from, &sent[(audio.at + 1) as usize & 1]);
                }
                let batch = Batch { mem: &audio.side.mem, running: &audio.side.parts[n / 2].running };
                batch.sample(audio.at, n, &mut audio.cores[n], &mut audio.shared[n]);
            }
            for (shared, sent) in audio.shared.iter_mut().zip(&mut audio.sent) {
                std::mem::swap(&mut shared.out, &mut sent[audio.at as usize & 1]);
            }
            trade(&mut audio.shared[DSPS - 2..], &mut audio.common);
            let out = heard(&audio.shared[DSPS - 1]);
            audio.usb.after(&audio.shared[DSPS - 1].usb);
            audio.triggers.sample(audio.at, &out[2..], cycles_per_sample);
            audio.out.push(out);
            if audio.probes.is_empty() {
                audio.at += 1;
                continue;
            }
            let row = audio.probes.iter().map(|&(n, bank, at)| {
                let core = &audio.cores[n];
                let i = (at + 1).wrapping_sub(core.t as usize) & 0x7ff;
                match bank {
                    0 => core.bank0[i] as f32,
                    1 => core.bank1[i] as f32,
                    5 => core.bank5[at & 0x3ff] as f32,
                    _ => core.params[at & 0x7ff] as f32,
                }
            });
            audio.probed.push(row.collect());
            audio.at += 1;
        }
    }
}

impl Dsp {
    /// Whether DSPM's program is only markers, no-ops and an end. Read as the other DSPs' programs are,
    /// which is likely right: it opens and closes as theirs do.
    fn dspm_idles(&self) -> bool {
        let half = |h: usize| (self.mem.get(word(DSPM_PROGRAM) + (h >> 1 & 0x3fff)) >> (16 * (!h & 1))) as u16;
        let mut pc = 0;
        while pc < 0x8000 {
            let insn = decode::decode(&std::array::from_fn::<u16, 32, _>(|i| half(pc + i)));
            // Markers, f7 in the second unit, do nothing measurable on a SYSTEM-8.
            let nothing = |op: &Op| match op {
                Op::B { w, .. } => w & 0x8ff0 == 0x8f70,
                _ => matches!(op, Op::Halt | Op::Return),
            };
            if insn.bad || !insn.ops.iter().all(|(op, _)| nothing(op)) {
                return false;
            }
            if insn.ops.iter().any(|(op, _)| matches!(op, Op::Halt | Op::Return)) {
                return true;
            }
            pc += insn.len as usize;
        }
        false
    }

    /// Reads a register. For one that `is_theirs`, `catch_up` first.
    pub fn read(&mut self, a: u32) -> u32 {
        let a = unpaged(a);
        let off = a - BASE;
        if let Some((_, 0)) = env_entry(a) {
            self.audio.side.look(self.sample, a);
            self.tell();
        }
        if let Some(at) = data_place(a) {
            return encode_data(*at.of(&mut self.audio.cores[at.dsp]), at.view);
        }
        match off {
            POSITION => (self.sample as u32).wrapping_neg() & 0x7f_ffff,
            0x300..0x378 => self.events[(off as usize - 0x300) / 4],
            _ => self.mem.get(word(a)),
        }
    }

    /// Writes a register. Live DSPs hear of it when they get to this sample.
    pub fn write(&mut self, a: u32, v: u32) {
        self.writes += 1;
        if let Some(log) = &mut self.log {
            log.push((self.sample, a, v));
        }
        let a = unpaged(a);
        self.audio.side.write(self.sample, a, v);
        self.tell();
        let w = word(a);
        if data_place(a).is_some() {
            let audio = &mut self.audio;
            if v != 0 {
                audio.set = (a, self.sample);
            } else if audio.set.0 == a && self.sample <= audio.set.1 + 8 {
                audio.hurry = self.sample + HURRY;
            }
        }
        if let Some(base) = program_port_base(a) {
            patch(&self.mem, base, a, v, |_| ());
        }
        match a {
            DSPM_CONTROL => {
                let on = v >> 28 == 3;
                self.dspm = Dspm { on, busy: on && !self.dspm_idles(), ..self.dspm };
            }
            DSPM_TASK if v >> 24 & 0x7f != 0 => self.dspm.tasks += 1,
            _ => {}
        }
        match a - BASE {
            // Cluster reset and the delay memory fills: bit 31 reads back clear when done.
            0x0c => self.mem.set(w, v & 0x7fff_ffff),
            0x44 | 0x54 => {
                self.mem.set(w, v & 0x7fff_ffff);
                if v >> 28 & 1 == 1 {
                    self.raise(EVENT_FILL, 1);
                }
            }
            o @ 0x300..0x378 => self.events[(o as usize - 0x300) / 4] = v,
            _ => {
                self.mem.set(w, v);
                if let Some((dsp, 0xc)) = env_entry(a) {
                    // Only the DSPs know the value it starts from.
                    if let Some(i) = arm(&self.mem, &mut self.running, dsp, w - 3, self.sample, 0.0) {
                        self.finish(i);
                    }
                    self.find_due();
                }
            }
        }
    }

    fn finish(&mut self, i: usize) {
        let r = done(&self.mem, &mut self.running, i);
        if r.interrupt {
            self.raise(EVENT_ENV + r.dsp, 1);
        }
    }

    fn find_due(&mut self) {
        self.due = self.running.iter().map(|r| r.start + r.samples).min().unwrap_or(u64::MAX);
    }

    fn raise(&mut self, event: usize, status: u32) {
        self.events[event] = status;
    }

    /// `store` is what is known of the sample store. Live DSPs may stay behind for a while and then do many samples at
    /// once, which changes nothing in the sound and is much quicker: one at a time can't be shared among threads.
    pub fn poll(&mut self, now: u64, store: &[u8]) {
        self.sample = now / self.cycles_per_sample;
        self.store = store.len();
        if !self.can_lag() {
            self.run_audio(self.sample, store);
        }
        if self.sample < self.due {
            return;
        }
        let mut i = 0;
        while i < self.running.len() {
            if self.sample >= self.running[i].start + self.running[i].samples {
                self.finish(i);
            } else {
                i += 1;
            }
        }
        self.find_due();
    }

    fn can_lag(&self) -> bool {
        self.audio.live && self.audio.on && self.sample < self.audio.at + LAZY
    }

    /// Whether `poll` would do nothing yet.
    pub fn can_wait(&self, now: u64) -> bool {
        self.audio.live && now < self.next_event() && now / self.cycles_per_sample < self.audio.at + LAZY
    }

    pub fn next_event(&self) -> u64 {
        self.due.saturating_mul(self.cycles_per_sample)
    }

    pub fn irqs(&self) -> impl Iterator<Item = (usize, bool)> {
        let mask = self.mem.get(0x200 / 4);
        self.events.iter().enumerate().map(move |(n, &s)| (EVENT_IRQ + n, s != 0 && mask >> n & 1 == 1))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A DSP cluster whose DSPM is loaded with these words, the last halfword through the loading port as
    /// core 1 does, and switched on.
    fn dspm(words: &[u32], last: u32) -> Dsp {
        let mut dsp = Dsp::new(180_000_000);
        dsp.write(DSPM_LOAD - 4, 2 << 28 | 4 * words.len() as u32);
        dsp.write(DSPM_LOAD, last);
        for (i, &v) in words.iter().enumerate() {
            dsp.write(DSPM_PROGRAM + 4 * i as u32, v);
        }
        dsp.write(DSPM_CONTROL, 0x3200_0000);
        dsp
    }

    #[test]
    fn dspm_loads_through_its_own_port() {
        let mut dsp = dspm(&[0x0a02_ff70, 0x0001_0001], 0x1234_0000);
        assert_eq!([0, 4, 8].map(|at| dsp.read(DSPM_PROGRAM + at)), [0x0a02_ff70, 0x0001_0001, 0x1234_0000]);
        // Nothing of it lands in the other six.
        assert!((0..6).all(|n| dsp.read(PROGRAM + (n << 20) + 8) == 0));
    }

    #[test]
    fn dspm_is_only_idle_with_a_program_that_does_nothing() {
        assert_eq!(dspm(&[0x0a02_ff70, 0x0001_0001], 0).dspm, Dspm { on: true, busy: false, tasks: 0 });
        // A load from memory, and a class nobody knows.
        assert!(dspm(&[0x0c03_0fe0, 0x4000_0001], 0).dspm.busy);
        assert!(dspm(&[0xffe2_0000], 0).dspm.busy);
    }

    #[test]
    fn dspm_tasks_are_counted() {
        let mut dsp = dspm(&[], 0);
        dsp.write(DSPM_TASK, 0x0200_0007);
        assert_eq!(dsp.dspm.tasks, 1);
    }
}

