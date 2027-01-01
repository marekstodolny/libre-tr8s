//! Memory-mapped I/O.
//!
//! Every register without a model below behaves as plain storage and is counted in `seen`, so an
//! access the firmware makes that nobody has explained is always visible.
use crate::bus::Bus;
use std::collections::BTreeMap;

pub mod dma;
pub mod flash;
pub mod lcd;
pub mod leds;
pub mod midi;
pub mod nor;
pub mod panel;
pub mod pl080;
pub mod sd;
pub mod serial;
pub mod tempo;
pub mod timer;
pub mod triggers;
pub mod usb;
use dma::Dma;
use serial::{Sent, Serial};

#[derive(Default, Clone, Debug)]
pub struct Seen {
    pub reads: u64,
    pub writes: u64,
    pub last: u32,
    pub first_pc: u32,
    pub last_pc: u32,
    pub cores: u8,
}

/// Plain storage for 4 KB of registers, and a note of how each was used.
struct Page {
    words: [u32; 1024],
    seen: Vec<Seen>,
}

/// Every device, and storage for registers that have none.
pub struct Io {
    pages: Vec<Option<Box<Page>>>,
    pub dma: [Dma; 2],
    /// Emulated time in CPU cycles, updated by the machine.
    pub now: u64,
    /// Start of the current CPU instruction. Only DSP accesses and DSP polls
    /// use this clock. Direct bus access and a debugger's look keep using `now`.
    pub(crate) dsp_cycle: Option<u64>,
    pub cpu_hz: u64,
    pub crc: u32,
    /// Interrupt lines that changed since the machine last looked.
    pub irq_changes: Vec<(usize, bool)>,
    irq_levels: Vec<bool>,
    pub serial: Vec<Serial>,
    /// The boot flash and its controller.
    pub qspi: flash::Controller,
    pub lcd: lcd::Lcd,
    /// What was sent to the display, once this is set: the cycle, whether it was data, and the byte.
    #[cfg(feature = "probe")]
    pub lcd_log: Option<Vec<(u64, [u8; 2])>>,
    pub leds: leds::Leds,
    /// The sample flash.
    pub nor: nor::Nor,
    /// The panel processor: buttons, knobs and the pad.
    pub panel: panel::Panel,
    pub pl080: pl080::Pl080,
    pub sd: sd::Sd,
    /// The timer that sets the sequencer's pace.
    pub tempo: tempo::Tempo,
    /// Sends clocks to MIDI IN.
    pub midi_clock: midi::Clock,
    /// The TRIGGER OUT jack.
    pub trigger: triggers::Pin,
    pub timer: timer::Timer,
    pub usb: usb::Usb,
    pub dsp: crate::dsp::Dsp,
    /// Bytes sent on serial channels that have no device model, by channel.
    pub sent: Vec<Vec<(u64, u8)>>,
    /// Main-CPU inputs held low (bits of GPIO word 0x4002621C).
    pub keys_low: u32,
    /// DMA channels started that nothing here knows how to feed.
    pub idle_dma: BTreeMap<(usize, usize), dma::Channel>,
    /// The next time any device needs attention.
    due: u64,
    dirty: bool,
    /// A device register was written since the last `poll`.
    pub wrote: bool,
}

pub const LCD_CHANNEL: usize = 7;
pub const PANEL_CHANNEL: usize = 4;
pub const LED_CHANNEL: usize = 0;
pub const MIDI_CHANNEL: usize = 5;
/// 4 KB register pages from 0x40000000; anything beyond shares the last one.
const PAGES: usize = 0x2000;
/// GPIO word whose bit 25 releases the panel from reset.
const PANEL_RESET: u32 = 0x4002_6218;
/// The input word 0x4002620C with the rear power switch on.
pub(crate) const POWER_SWITCH_ON: u32 = !(1 << 9);
/// Carries USB audio between the endpoints and the DSPs. Its registers are plain storage here, but for
/// the endpoint gate in the middle.
const BRIDGE: u32 = 0x4008_0000;
const BRIDGE_END: u32 = 0x4008_1000;
const PL080_IRQ: usize = 18;
/// Interrupts from pins, a bit each: mask, level (inverted for USB power) and which level interrupts.
/// Only bit 2, power from the USB socket, is modelled.
const PIN_MASK: u32 = 0x4005_0000;
const PIN_LEVEL: u32 = 0x4005_000c;
const PIN_POLARITY: u32 = 0x4005_0014;
const USB_POWER: usize = 2;
const DMA_BASE: [u32; 2] = [0x4000_1000, 0x4003_0000];

/// The usual CRC-32, which the firmware's stores are checked with.
pub fn crc32(bytes: &[u8]) -> u32 {
    !bytes.iter().fold(!0, |crc, &b| feed_crc(crc, 1, b.into()))
}

/// Feeds the low `size` bytes of a word to a CRC-32 under way.
pub(crate) fn feed_crc(mut crc: u32, size: u32, value: u32) -> u32 {
    for b in value.to_le_bytes().into_iter().take(size as usize) {
        crc ^= u32::from(b);
        for _ in 0..8 {
            crc = crc >> 1 ^ if crc & 1 == 1 { 0xedb8_8320 } else { 0 };
        }
    }
    crc
}

impl Default for Io {
    fn default() -> Self {
        Self::new()
    }
}

impl Io {
    pub fn new() -> Self {
        Io {
            pages: (0..PAGES).map(|_| None).collect(),
            dma: Default::default(),
            now: 0,
            dsp_cycle: None,
            cpu_hz: 180_000_000,
            crc: 0,
            irq_changes: vec![],
            irq_levels: vec![false; 240],
            serial: (0..16).map(|_| Serial::default()).collect(),
            qspi: flash::Controller::new(vec![0xff; 256]),
            lcd: Default::default(),
            #[cfg(feature = "probe")]
            lcd_log: None,
            leds: Default::default(),
            nor: Default::default(),
            panel: panel::Panel::new(180_000_000),
            pl080: Default::default(),
            sd: sd::Sd::new(180_000_000),
            tempo: Default::default(),
            midi_clock: Default::default(),
            trigger: Default::default(),
            timer: Default::default(),
            usb: Default::default(),
            dsp: crate::dsp::Dsp::new(180_000_000),
            sent: vec![vec![]; 16],
            keys_low: 0,
            idle_dma: BTreeMap::new(),
            due: 0,
            dirty: false,
            wrote: false,
        }
    }

    /// Core 1 starts once core 0 clears its reset bit.
    pub fn core1_released(&self) -> bool {
        self.stored(0x4005_1054) & 1 == 1 && self.stored(0x4005_1058) & 1 == 0
    }

    /// When something next happens without the CPU's help.
    pub fn next_event(&self) -> u64 {
        self.due
    }

    /// Advance devices to `now`.
    pub fn poll(&mut self, bus: &mut Bus) {
        if self.now < self.due && !self.dirty {
            return;
        }
        self.dirty = false;
        self.wrote = false;
        self.sd.poll(self.now);
        self.run_dma(bus);
        self.set_irq(sd::IRQ, self.sd.interrupt());
        self.panel.poll(self.now);
        if !self.panel.to_host.is_empty() {
            let bytes = std::mem::take(&mut self.panel.to_host);
            self.serial[PANEL_CHANNEL].incoming.extend(bytes);
        }
        while self.midi_clock.tick(self.now) {
            self.serial[MIDI_CHANNEL].line_in_next(0xf8, self.now);
        }
        for n in 0..self.serial.len() {
            for sent in self.serial[n].poll(self.now) {
                match sent {
                    Sent::I2c(b) if n == LED_CHANNEL && b[0] == 0xa0 => self.leds.write(&b[1..]),
                    Sent::I2cRead(0xa1) if n == LED_CHANNEL => {
                        let b = self.leds.read();
                        self.serial[n].i2c_answer(b);
                    }
                    Sent::I2cRead(b) => self.sent[n].push((self.now, b)),
                    Sent::Byte(_) if n == LCD_CHANNEL => {}
                    Sent::Byte(b) if n == PANEL_CHANNEL => self.panel.receive(b, self.now),
                    Sent::Byte(b) => {
                        self.sent[n].push((self.now, b));
                    }
                    Sent::I2c(b) => self.sent[n].extend(b.into_iter().map(|b| (self.now, b))),
                }
            }
            for (i, on) in self.serial[n].irqs().into_iter().enumerate() {
                self.set_irq(serial::irq(n) + i, on);
            }
        }
        self.tempo.poll(self.now);
        self.set_irq(tempo::IRQ, self.tempo.interrupt());
        self.timer.poll(self.now);
        self.set_irq(timer::IRQ, self.timer.interrupt());
        self.usb.poll(self.now, self.cpu_hz);
        self.set_irq(usb::IRQ, self.usb.interrupt());
        for (irq, on) in self.usb.endpoint_irqs() {
            self.set_irq(irq, on);
        }
        // The pin is low while there is power. The firmware flips the polarity each time, to hear of
        // the opposite change next.
        let high = !self.usb.host.plugged();
        let wanted = self.stored(PIN_POLARITY) >> USB_POWER & 1 == 1;
        let masked = self.stored(PIN_MASK) >> USB_POWER & 1 == 1;
        self.set_irq(USB_POWER, high == wanted && !masked);
        let usb = self.usb_audio();
        let set = &self.dsp.audio.usb;
        let changed = usb != [set.to_computer, set.from_computer];
        if changed || !self.dsp.can_wait(self.now) {
            self.poll_dsp();
        }
        if changed {
            self.dsp.catch_up(&self.nor.data);
            // What was made so far went the way things were until now.
            [self.dsp.audio.usb.to_computer, self.dsp.audio.usb.from_computer] = usb;
        }
        let irqs: [(usize, bool); 30] = std::array::from_fn(|n| self.dsp.irqs().nth(n).unwrap());
        for (irq, on) in irqs {
            self.set_irq(irq, on);
        }
        self.due = self.serial.iter().map(Serial::next_event).min().unwrap_or(u64::MAX).min(self.dsp.next_event()).min(self.panel.next_event()).min(self.tempo.next_event()).min(self.midi_clock.next_event()).min(self.timer.next_event()).min(self.usb.host.next_event()).min(self.sd.next_event());
    }

    /// Channels of USB audio to the computer and from it: what the firmware set, if the bridge runs, that
    /// direction is on and the computer has the endpoint open.
    fn usb_audio(&self) -> [usize; 2] {
        let runs = self.stored(BRIDGE + 0x380) >> 2 & 1 == 1;
        [(0x900, 0xe), (0x800, 0xd)].map(|(block, ep)| {
            let set = self.stored(BRIDGE + block);
            let on = self.stored(BRIDGE + block + 4) & 1 == 1;
            if runs && on && self.usb.open(ep) { (set >> 16) as usize } else { 0 }
        })
    }

    fn set_irq(&mut self, irq: usize, on: bool) {
        if irq < 240 && self.irq_levels[irq] != on {
            self.irq_levels[irq] = on;
            self.irq_changes.push((irq, on));
        }
    }

    fn poll_dsp(&mut self) {
        self.dsp.poll(self.dsp_cycle.unwrap_or(self.now), &self.nor.data);
    }

    fn lcd_byte(&mut self, b: u8) {
        // 0x40026218 bit 29 selects data.
        let data = self.stored(0x4002_6218) >> 29 & 1 == 1;
        #[cfg(feature = "probe")]
        if let Some(log) = &mut self.lcd_log {
            log.push((self.now, [data as u8, b]));
        }
        if data { self.lcd.data(b) } else { self.lcd.command(b) }
    }

    /// Look at the devices again soon: something outside changed.
    pub fn touch(&mut self) {
        self.dirty = true;
    }

    /// Feed bytes to a serial channel from outside, at the rate the firmware set.
    pub fn receive(&mut self, channel: usize, bytes: &[u8]) {
        self.serial[channel].line_in(bytes, self.now);
        self.dirty = true;
    }

    /// Serve hardware-triggered DMA channels whose device is ready.
    fn run_dma(&mut self, bus: &mut Bus) {
        while self.pl080.start != 0 {
            let n = self.pl080.start.trailing_zeros();
            let t = self.pl080.step(n, |a| bus.read32(a));
            self.transfer(bus, t);
        }
        self.set_irq(PL080_IRQ, self.pl080.interrupt());
        for d in 0..2 {
            for n in 0..8 {
                while let Some(c) = self.dma[d].waiting(n) {
                    let to = serial::channel_at(c.dst).filter(|x| x.1 == 8);
                    let ready = match to {
                        Some((s, _)) => self.serial[s].wants_dma(),
                        None if c.src == sd::FIFO || c.dst == sd::FIFO => self.sd.dma_ready(c.src == sd::FIFO),
                        None if c.dst >> 8 == 0x4000_40 => self.qspi.dma_wanted(),
                        None => c.src >> 8 == 0x4000_40 && self.qspi.dma_ready(),
                    };
                    if !ready {
                        if to.is_none() && ![c.src, c.dst].iter().any(|&a| a >> 8 == 0x4000_40 || a == sd::FIFO) {
                            self.idle_dma.insert((d, n), c);
                        }
                        break;
                    }
                    let t = self.dma[d].take_block(n);
                    self.transfer(bus, t);
                }
                let irq = [31, 0][d] + n;
                if d == 0 {
                    self.set_irq(irq, self.dma[d].interrupt(n));
                }
            }
        }
    }

    fn page_index(a: u32) -> usize {
        ((a.wrapping_sub(0x4000_0000) >> 12) as usize).min(PAGES - 1)
    }

    fn page(&mut self, a: u32) -> &mut Page {
        self.pages[Self::page_index(a)].get_or_insert_with(|| Box::new(Page { words: [0; 1024], seen: vec![Seen::default(); 1024] }))
    }

    /// The word last written to a register, or zero.
    pub fn stored(&self, a: u32) -> u32 {
        self.pages[Self::page_index(a)].as_ref().map_or(0, |p| p.words[(a >> 2 & 1023) as usize])
    }

    pub fn store(&mut self, a: u32, size: u32, v: u32) {
        let shift = 8 * (a & 3);
        let mask = if size == 4 { u32::MAX } else { ((1 << (8 * size)) - 1) << shift };
        let w = &mut self.page(a).words[(a >> 2 & 1023) as usize];
        *w = *w & !mask | v << shift & mask;
    }

    fn note(&mut self, bus: &Bus, a: u32, write: bool, v: u32) {
        let (core, pc) = bus.who;
        let e = &mut self.page(a).seen[(a >> 2 & 1023) as usize];
        if e.cores == 0 {
            e.first_pc = pc;
        }
        if write { e.writes += 1 } else { e.reads += 1 }
        e.last = v;
        e.last_pc = pc;
        e.cores |= 1 << core;
    }

    /// Every register used without a model behind it.
    pub fn seen(&self) -> impl Iterator<Item = (u32, &Seen)> {
        self.pages.iter().enumerate().filter_map(|(n, p)| Some((n, p.as_ref()?))).flat_map(|(n, p)| {
            p.seen.iter().enumerate().filter(|s| s.1.cores != 0).map(move |(i, s)| (0x4000_0000 + (n as u32) * 4096 + i as u32 * 4, s))
        })
    }

    pub fn read(&mut self, bus: &mut Bus, a: u32, size: u32) -> u32 {
        if a >> 8 == 0x4000_40 {
            return self.qspi.read(a & 0xff, size);
        }
        if (usb::BASE..usb::BASE + usb::SIZE).contains(&a) {
            return self.usb.read(a - usb::BASE, size);
        }
        if sd::Sd::owns(a) {
            self.dirty = true;
            return self.sd.read(a, size);
        }
        if nor::WINDOW.contains(&a) {
            return self.nor.read_window(a, size);
        }
        let v = self.read_word(bus, a & !3) >> (8 * (a & 3));
        if size == 4 { v } else { v & ((1 << (8 * size)) - 1) }
    }

    fn read_word(&mut self, bus: &mut Bus, a: u32) -> u32 {
        for (n, base) in DMA_BASE.into_iter().enumerate() {
            if (base..base + 0x100).contains(&a) {
                return self.dma[n].read(a - base);
            }
        }
        if let Some((n, off)) = serial::channel_at(a) {
            self.dirty = true;
            return self.serial[n].read(off);
        }
        match a {
            // GPIO inputs: keys pull low. The rear power switch is bit 9, high when it is off.
            0x4002_621c => !self.keys_low,
            0x4002_620c => POWER_SWITCH_ON,
            // Free-running timer: 5.625 MHz, from the divisor 5625 in the firmware's millisecond clock.
            0x4003_c018 => (self.now as u128 * 5_625_000 / self.cpu_hz as u128) as u32,
            0x4003_1000..=0x4003_1fff => self.pl080.read(a & 0xfff),
            tempo::BASE..0x4002_50a0 => self.tempo.read(a - tempo::BASE),
            timer::BASE..0x4002_4020 => self.timer.read(a - timer::BASE),
            usb::GATE | usb::LATCH => self.usb.read_gate(a),
            PIN_LEVEL => self.stored(a) & !(1 << USB_POWER) | (!self.usb.host.plugged() as u32) << USB_POWER,
            0x4110_00e0..=0x4110_00e8 => self.nor.read(a & 0xff),
            crate::dsp::BASE..crate::dsp::END => {
                self.poll_dsp();
                if self.dsp.is_theirs(a) {
                    self.dsp.catch_up(&self.nor.data);
                }
                self.dirty = true;
                self.dsp.read(a)
            }
            // CPU cycle counter: the firmware counts 180,000 to the millisecond and
            // scales microseconds by the clock rate at 0x40026030, which the boot loader leaves.
            0x4010_b000 => self.now as u32,
            0x4002_6030 => self.cpu_hz as u32,
            0x4010_5080 => !self.crc,
            // Bit 0 says that the audio clock runs steadily. Confirmed by The Construct OS: it writes 0x25800001 to
            // 0x40026018, waits for this bit, and stays silent without it. Guess: that bit 0 there is what starts the
            // clock, that it takes no time, and that the boot loader has done all this before v3.00, which doesn't.
            0x4002_601c => self.stored(0x4002_6018) & 1,
            _ => {
                let v = self.stored(a);
                self.note(bus, a, false, v);
                v
            }
        }
    }

    fn changed(&mut self) {
        self.dirty = true;
        self.wrote = true;
    }

    pub fn write(&mut self, bus: &mut Bus, a: u32, size: u32, v: u32) {
        if a >> 8 == 0x4000_40 {
            // This register lets DMA start.
            self.dirty |= a & 0xfc == 0x34;
            return self.qspi.write(a & 0xff, size, v);
        }
        if (usb::BASE..usb::BASE + usb::SIZE).contains(&a) {
            self.usb.write(a - usb::BASE, size, v);
            return self.changed();
        }
        if sd::Sd::owns(a) {
            self.changed();
            return self.sd.write(a, size, v, self.now);
        }
        if let Some((n, off)) = serial::channel_at(a) {
            self.changed();
            if n == LCD_CHANNEL && off == 8 {
                self.lcd_byte(v as u8);
            }
            return self.serial[n].write(off, v, self.now);
        }
        for (n, base) in DMA_BASE.into_iter().enumerate() {
            if (base..base + 0x100).contains(&a) {
                self.changed();
                if let Some(t) = self.dma[n].write(a - base, v) {
                    self.transfer(bus, t);
                }
                return;
            }
        }
        match a {
            0x4003_1000..=0x4003_1fff => {
                self.pl080.write(a & 0xfff, v);
                self.changed();
            }
            tempo::BASE..0x4002_50a0 => {
                self.tempo.write(a - tempo::BASE, v, self.now);
                self.changed();
            }
            timer::BASE..0x4002_4020 => {
                self.timer.write(a - timer::BASE, v, self.now);
                self.changed();
            }
            usb::GATE | usb::LATCH => {
                self.usb.write_gate(a, v);
                self.changed();
            }
            PIN_MASK | PIN_POLARITY => {
                self.store(a, size, v);
                self.changed();
            }
            BRIDGE..BRIDGE_END => {
                self.note(bus, a, true, v);
                self.store(a, size, v);
                self.changed();
            }
            0x4110_00e0..=0x4110_00e8 => self.nor.write(a & 0xff, v),
            crate::dsp::BASE..crate::dsp::END => {
                self.poll_dsp();
                let v = if size == 4 {
                    v
                } else {
                    let shift = 8 * (a & 3);
                    let mask = ((1 << (8 * size)) - 1) << shift;
                    self.dsp.mem.get(((a & !3) - crate::dsp::BASE) as usize / 4) & !mask | v << shift & mask
                };
                self.dsp.write(a & !3, v);
                self.dirty = true;
                self.wrote |= a < crate::dsp::BASE + 0x1000;
            }
            0x4010_5084 => self.crc = !0,
            0x4010_5000 => self.crc = feed_crc(self.crc, size, v),
            _ => {
                self.note(bus, a, true, v);
                let before = self.stored(PANEL_RESET);
                self.store(a, size, v);
                let after = self.stored(PANEL_RESET);
                // The same word holds the TRIGGER OUT pin.
                const { assert!(PANEL_RESET == triggers::PORT) };
                self.trigger.write(before, after, self.now);
                if (before ^ after) >> 25 & 1 == 1 {
                    self.panel.reset(after >> 25 & 1 == 0, self.now);
                    self.changed();
                }
            }
        }
    }

    /// Move `units` items, as a DMA channel does.
    fn transfer(&mut self, bus: &mut Bus, t: dma::Transfer) {
        let (mut s, mut d) = (t.src, t.dst);
        for _ in 0..t.bytes / t.width {
            let v = match (bus.is_ram(s), t.width) {
                (false, w) => self.read(bus, s, w),
                (_, 4) => bus.read32(s),
                (_, 2) => bus.read16(s) as u32,
                _ => bus.read8(s) as u32,
            };
            match (bus.is_ram(d), t.width) {
                (false, w) => self.write(bus, d, w, v),
                (_, 4) => bus.write32(d, v),
                (_, 2) => bus.write16(d, v as u16),
                _ => bus.write8(d, v as u8),
            }
            if t.src_inc { s = s.wrapping_add(t.width) }
            if t.dst_inc { d = d.wrapping_add(t.width) }
        }
    }
}
