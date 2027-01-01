//! The whole board: two cores, their bus, and time.
use crate::bus::Bus;
use crate::cpu::{Cpu, Stop};
use crate::io::triggers::Pulse;
use std::sync::Arc;
use sha2::{Digest, Sha256};

/// Where the main image is loaded, and where it starts.
pub const IMAGE_BASE: u32 = 0x6000_0000;
/// Checksum of the v3.00 main image.
pub const V300_SHA256: &str = "136e07fa827071a74e4eb5280496d177092f35cdc3a61a8c6cee445335a9c578";
const CORE1_VECTORS: u32 = 0x0110_0000;
const DOORBELL_IRQ: usize = 6;
/// Cycles each core runs before the other gets a turn.
const QUANTUM: u64 = 200;

/// A whole TR-8S. The same files, calls and times always give the same result: nothing here reads the
/// Mac's clock.
pub struct Machine {
    /// Memory and every device, the latter in `bus.io`.
    pub bus: Bus,
    /// Core 0 runs the panel, sequencer and files, core 1 the voices.
    pub cpu: [Cpu; 2],
    /// Time since power-on in CPU cycles, `hz` of them a second.
    pub now: u64,
    /// Tells which firmware this is; see [`V300_SHA256`].
    pub image_sha256: String,
    /// The image, while stand-ins for missing recordings wait for the firmware's list of them.
    stand_ins: Option<(Vec<u8>, u64)>,
    led_outputs: Vec<u8>,
    irq_changes: Vec<(usize, bool)>,
    /// Shorter turns for the cores than usual, to see what depends on them. It changes how soon one core sees the
    /// other, and how often devices and SysTick are looked at.
    #[cfg(feature = "probe")]
    pub diagnostic_quantum: Option<std::num::NonZeroU8>,
}

/// Size of the boot SPI flash.
pub const FLASH_SIZE: usize = 1 << 24;
const APP1: usize = 0x6_0000;

/// The boot flash as an update would leave it: `saved` (16 MB, or an empty memory if there is none), with the
/// image in the App1 partition. The firmware reads its version from the 64-byte trailer after the
/// image, which isn't part of an image file, so the known one is rebuilt here.
pub fn flash_for(image: &[u8], saved: Option<Vec<u8>>) -> Vec<u8> {
    let mut f = saved.unwrap_or_else(crate::empty::flash);
    f.resize(FLASH_SIZE, 0xff);
    if APP1 + 0x60 + image.len() + 64 > FLASH_SIZE {
        return f;
    }
    let mut head = [0u8; 0x60];
    head[..9].copy_from_slice(b"App1_Main");
    for (at, v) in [(0x28, IMAGE_BASE), (0x30, 0x6_0040), (0x40, 0x6_0060), (0x44, image.len() as u32), (0x48, IMAGE_BASE)] {
        head[at..at + 4].copy_from_slice(&v.to_le_bytes());
    }
    let version: &[u8; 8] = if sha256(image) == V300_SHA256 { b"VER.3.00" } else { b"VER.?.??" };
    let mut tail = [0u8; 64];
    tail[16..32].copy_from_slice(b"Roland RPG42_C0A");
    tail[32..40].copy_from_slice(version);
    let at = APP1 + 0x60;
    f[APP1..at].copy_from_slice(&head);
    f[at..at + image.len()].copy_from_slice(image);
    f[at + image.len()..at + image.len() + 64].copy_from_slice(&tail);
    f
}

/// SHA-256 in lowercase hex.
pub fn sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

impl Machine {
    /// Switched on, but not yet run. `image` is a main image. `flash` is the 16 MB boot SPI flash,
    /// where the firmware keeps kits, patterns and settings; get it from [`flash_for`]. The sample flash
    /// starts empty: put a dump in `bus.io.nor.data`.
    pub fn new(image: &[u8], flash: Vec<u8>) -> Self {
        let mut bus = Bus::new();
        bus.load(IMAGE_BASE, image);
        #[cfg(translates)]
        bus.translate(true);
        bus.io.qspi.flash.data = flash;
        bus.io.panel.find_glyphs(image);
        let mut cpu = [Cpu::new(0), Cpu::new(1)];
        // The boot loader's stack; the reset handler sets its own before using much of it.
        cpu[0].start(0x2001_fffc, IMAGE_BASE);
        cpu[1].held_in_reset = true;
        let image_sha256 = sha256(image);
        Machine {
            bus, cpu, now: 0, image_sha256, stand_ins: None,
            led_outputs: crate::front::find_led_table(image), irq_changes: vec![],
            #[cfg(feature = "probe")]
            diagnostic_quantum: None,
        }
    }

    /// Press or release a button by its number in `front`.
    pub fn button(&mut self, id: u8, down: bool) {
        let io = &mut self.bus.io;
        if id >= crate::front::SHIFT {
            let bit = 1 << (17 + id - crate::front::SHIFT);
            io.keys_low = if down { io.keys_low | bit } else { io.keys_low & !bit };
        } else {
            io.panel.button(id as usize, down);
            io.touch();
        }
    }

    /// Set a knob or fader by its number in `front`, 0 to 255.
    pub fn value(&mut self, id: u8, v: u8) {
        self.bus.io.panel.value(id as usize, v);
        self.bus.io.touch();
    }

    /// Turn the VALUE (0) or TEMPO (1) encoder.
    pub fn encoder(&mut self, id: usize, delta: i8) {
        self.bus.io.panel.encoder(id, delta);
        self.bus.io.touch();
    }

    /// Puts an SD card in, or takes it out, and returns the one that was there.
    pub fn insert_card(&mut self, card: Option<crate::card::Shared>) -> Option<crate::card::Shared> {
        let io = &mut self.bus.io;
        io.touch();
        io.sd.insert(card)
    }

    /// Press on the pad with this force, 0 to 255.
    pub fn pad(&mut self, force: u8) {
        self.bus.io.panel.pad(force);
        self.bus.io.touch();
    }

    /// Brightness of a light by its number in `front`, 0 to 255.
    pub fn led(&self, n: u8) -> u8 {
        self.led_outputs.get(n as usize).map_or(0, |&o| self.bus.io.leds.level(o as usize))
    }

    /// A light's red, green and blue, 0 to 255. Single lights give the same value three times.
    pub fn light(&self, led: crate::front::Led) -> [u8; 3] {
        use crate::front::Led::*;
        match led {
            One(n) => [self.led(n); 3],
            RedGreen(r, g) => [self.led(r), self.led(g), 0],
            Rgb(r, g, b) => [self.led(r), self.led(g), self.led(b)],
        }
    }

    /// Bytes sent to MIDI OUT since the last call, with the millisecond each left.
    pub fn take_midi(&mut self) -> Vec<(u64, u8)> {
        let ms = self.hz() / 1000;
        self.bus.io.sent[crate::io::MIDI_CHANNEL].drain(..).map(|(at, b)| (at / ms, b)).collect()
    }

    /// Send bytes to the MIDI IN socket. They arrive at MIDI's rate, one every 0.32 ms.
    pub fn midi_in(&mut self, bytes: &[u8]) {
        self.bus.io.receive(crate::io::MIDI_CHANNEL, bytes);
    }

    /// Send MIDI clocks at a tempo to the MIDI IN socket from now on, or stop with 0.
    pub fn midi_clock(&mut self, bpm: f64) {
        let io = &mut self.bus.io;
        io.midi_clock.set(bpm, self.now, io.cpu_hz);
        io.touch();
    }

    /// Trigger pulses that ended since the last call, in order of their start. Those on the ASSIGN
    /// OUT jacks come from the DSPs, so they need `dsp.audio.on`.
    pub fn take_triggers(&mut self) -> Vec<Pulse> {
        let io = &mut self.bus.io;
        let mut pulses = std::mem::take(&mut io.trigger.pulses);
        pulses.append(&mut io.dsp.audio.triggers.pulses);
        pulses.sort_by_key(|p| p.start);
        pulses
    }

    /// Plug a computer into the USB socket, or pull it out.
    pub fn usb_plug(&mut self, plugged: bool) {
        self.bus.io.usb.host.plug(plugged);
        self.bus.io.touch();
    }

    /// Whether `USB Audio` in UTILITY is ASGN, so that the drums have no USB channels of their own.
    pub fn usb_audio_is_assign(&mut self) -> bool {
        use crate::dsp::usb::{ASSIGN_OUT_1, THIRD};
        (f32::from_bits(self.bus.io.dsp.read(THIRD)) * 16384.0) as u32 == ASSIGN_OUT_1
    }

    /// Have the computer ask for USB audio with this many channels to it, 14 or 2, or stop with 0. The
    /// other way it uses 8 or 2. It waits until the device is found. `dsp.audio.usb` has the samples,
    /// made only while `dsp.audio.on`.
    pub fn usb_audio(&mut self, channels: usize) {
        let setting = match channels { 0 => 0, 2 => 2, _ => 1 };
        for interface in [1, 2] {
            self.bus.io.usb.host.choose(interface, setting);
        }
        self.bus.io.touch();
    }

    /// Send MIDI bytes over USB, once the computer has found the device.
    pub fn usb_send(&mut self, cable: u8, bytes: &[u8]) {
        self.bus.io.usb.host.send(cable, bytes);
        self.bus.io.touch();
    }

    /// MIDI that came over USB since the last call: the millisecond, the cable and the bytes of each event.
    pub fn take_usb(&mut self) -> Vec<(u64, u8, Vec<u8>)> {
        self.take_usb_timed().into_iter().map(|(at, cable, bytes)| (at as u64, cable, bytes)).collect()
    }

    /// The same, with fractions of a millisecond.
    pub fn take_usb_timed(&mut self) -> Vec<(f64, u8, Vec<u8>)> {
        let ms = self.hz() as f64 / 1000.0;
        let event = |(at, e)| {
            let (cable, bytes) = crate::io::usb::midi::unpack(&e);
            (at as f64 / ms, cable, bytes.to_vec())
        };
        self.bus.io.usb.host.received.drain(..).map(event).collect()
    }

    /// The text core 1 prints for its developers: 20 rows of 50 characters at 0x2008FBC4.
    pub fn core1_console(&self) -> Vec<String> {
        self.bus
            .slice(0x2008_fbc4, 25 * 50)
            .chunks(50)
            .map(|r| r.iter().map(|&b| if (0x20..0x7f).contains(&b) { b as char } else { ' ' }).collect::<String>().trim_end().to_string())
            .filter(|r| !r.is_empty())
            .collect()
    }

    /// CPU cycles a second.
    pub fn hz(&self) -> u64 {
        self.bus.io.cpu_hz
    }

    /// Counts writes to both flash chips.
    pub fn flash_writes(&self) -> u64 {
        self.bus.io.qspi.flash.writes + self.bus.io.nor.writes
    }

    /// The core that can't go on, and why. An unknown instruction or the firmware's own failed check does this.
    pub fn stopped(&self) -> Option<(usize, Stop)> {
        self.cpu.iter().find_map(|c| c.stop.map(|s| (c.id, s)))
    }

    /// Advance by at least `cycles`, stopping early if a core stops.
    pub fn run(&mut self, cycles: u64) {
        let end = self.now + cycles;
        self.bus.io.dsp.audio.player.gap = self.bus.io.nor.gap.clone();
        while self.now < end && self.stopped().is_none() {
            self.quantum::<true>(end, |_, _| {});
        }
        self.find_stand_ins();
    }

    /// Whether to play made-up sounds for recordings beyond the sample flash dump, rather than nothing.
    /// They start once the firmware has listed its recordings, in its first few seconds.
    pub fn set_stand_ins(&mut self, image: Option<&[u8]>) {
        self.stand_ins = image.map(|i| (i.to_vec(), self.now));
        self.bus.io.dsp.audio.player.stand_in(&[], 0);
    }

    fn find_stand_ins(&mut self) {
        let Some((image, due)) = &mut self.stand_ins else { return };
        if self.now < *due {
            return;
        }
        *due = self.now + self.bus.io.cpu_hz / 4;
        let found = crate::stand_ins::catalogue(image, self.bus.slice(0x2000_0000, 0x10_0000));
        if !found.is_empty() {
            self.bus.io.dsp.audio.player.stand_in(&found, self.bus.io.nor.data.len());
            self.stand_ins = None;
        }
    }

    /// Plays a recording at 96 kHz into EXT IN from now on, once or over and over. Only heard while the
    /// DSPs run.
    pub fn play_ext_in(&mut self, sound: Arc<Vec<[f32; 2]>>, again: bool) {
        let dsp = &mut self.bus.io.dsp;
        dsp.audio.ext_in.play(sound, self.now / dsp.cycles_per_sample, again);
    }

    /// Lets the DSPs catch up with the ARM cores. Otherwise they wait until a core needs them.
    pub fn run_dsps(&mut self) {
        self.bus.io.dsp.poll(self.now, &self.bus.io.nor.data);
        self.bus.io.dsp.catch_up(&self.bus.io.nor.data);
    }

    /// Like `run`, in milliseconds.
    pub fn run_ms(&mut self, ms: u64) {
        self.run(ms * self.hz() / 1000);
    }

    /// Like `run`, with the same result, calling `each` before every instruction. Much slower.
    pub fn run_traced(&mut self, cycles: u64, mut each: impl FnMut(&mut Cpu, &mut Bus)) {
        let end = self.now + cycles;
        while self.now < end && self.stopped().is_none() {
            self.quantum::<false>(end, &mut each);
        }
    }

    /// `SKIP` leaves out turns of loops that wait, as in `skip.rs`.
    #[inline(always)]
    fn quantum<const SKIP: bool>(&mut self, end: u64, mut each: impl FnMut(&mut Cpu, &mut Bus)) {
        let interval = QUANTUM;
        #[cfg(feature = "probe")]
        let interval = self.diagnostic_quantum.map_or(interval, |q| u64::from(q.get()));
        let mut until = self.now + interval;
        if self.cpu.iter().all(Cpu::idle) {
            // Nothing can happen until the next timer or device event.
            let next = self.cpu.iter().filter(|c| !c.held_in_reset).map(|c| c.syst_due).min().unwrap_or(end);
            until = next.min(self.bus.io.next_event()).clamp(until, end.max(until));
        } else {
            // Both cores must finish the old DSP sample before either can
            // complete a timer in the next one. The timer can be armed in
            // this same quantum, even one instruction before the edge.
            let period = self.bus.io.dsp.cycles_per_sample;
            let mut edge = self.now + (period - self.now % period);
            while edge < until {
                self.run_cores::<SKIP>(edge, &mut each, false);
                edge += period;
            }
        }
        self.run_cores::<SKIP>(until, &mut each, true);
        self.now = until;
        self.bus.io.now = until;
        self.bus.poll_io();
        for c in &mut self.cpu {
            for &(irq, on) in &self.bus.io.irq_changes {
                c.set_irq_level(irq, on);
            }
        }
        self.bus.io.irq_changes.clear();
        if self.cpu[1].held_in_reset && self.bus.io.core1_released() {
            let (sp, pc) = (self.bus.read32(CORE1_VECTORS), self.bus.read32(CORE1_VECTORS + 4));
            self.cpu[1].vtor = CORE1_VECTORS;
            self.cpu[1].start(sp, pc);
        }
    }

    /// Within one DSP sample, accesses still follow core order. Keep the
    /// existing SysTick cadence and the fast path for two idle cores.
    fn run_cores<const SKIP: bool>(&mut self, until: u64, each: &mut impl FnMut(&mut Cpu, &mut Bus), end_quantum: bool) {
        for i in 0..2 {
            let cpu = &mut self.cpu[i];
            if cpu.held_in_reset {
                cpu.cycles = until;
                continue;
            }
            self.bus.io.now = cpu.cycles;
            cpu.skip_to = if SKIP { until } else { 0 };
            let mut first = true;
            #[cfg(translates)]
            let mut starts = true;
            while cpu.cycles < until {
                if cpu.check || first {
                    first = false;
                    if cpu.check {
                        cpu.service(&mut self.bus);
                    }
                    if cpu.sleeping || cpu.stop.is_some() {
                        cpu.cycles = until;
                        break;
                    }
                }
                #[cfg(translates)]
                if SKIP && self.bus.jit.is_some() {
                    let ran = self.bus.run_translated(cpu, starts, until - cpu.cycles);
                    starts = false;
                    if ran > 0 {
                        continue;
                    }
                }
                each(cpu, &mut self.bus);
                self.bus.who = (i, cpu.pc);
                // A trigger store and the following timer store can
                // straddle an edge. Timestamp each at instruction entry.
                self.bus.io.dsp_cycle = Some(cpu.cycles);
                cpu.step(&mut self.bus);
                // An acknowledged interrupt must drop before its handler returns.
                if self.bus.io.wrote {
                    self.bus.io.now = cpu.cycles;
                    self.bus.poll_io();
                    for &(irq, on) in &self.bus.io.irq_changes {
                        cpu.set_irq_level(irq, on);
                    }
                    self.irq_changes.append(&mut self.bus.io.irq_changes);
                }
            }
            self.bus.io.dsp_cycle = None;
            if end_quantum {
                cpu.tick();
            }
            for &(irq, on) in &self.irq_changes {
                self.cpu[1 - i].set_irq_level(irq, on);
            }
            self.irq_changes.clear();
            // SEV is the doorbell between the cores: it also raises interrupt 6 on the other one.
            if std::mem::take(&mut self.bus.sev) {
                let other = &mut self.cpu[1 - i];
                other.set_pending(16 + DOORBELL_IRQ);
                other.event = true;
                if other.waiting_event && other.sleeping {
                    other.sleeping = false;
                    other.event = false;
                }
            }
        }
    }
}
