//! Multi-function serial channels, as in Fujitsu/Cypress FM4 parts: UART, clocked serial or I2C.
//!
//! Channel n is at 0x40021000 + n * 0x400 up to 9, then 0x40053800 + n * 0x400. The field names
//! are the FM4 manual's; this chip's bits match (see docs/hardware.md).
use std::collections::VecDeque;

const FIFO: usize = 64;

/// What a channel did that something outside it must react to.
#[derive(Debug, Clone, PartialEq)]
pub enum Sent {
    Byte(u8),
    /// A finished I2C write, address byte first.
    I2c(Vec<u8>),
    /// The address byte of an I2C read. Whoever is there answers with `i2c_answer`.
    I2cRead(u8),
}

#[derive(Default)]
#[cfg_attr(feature = "probe", derive(Clone))]
pub struct Serial {
    /// SMR in the low byte, SCR (or IBCR) above it.
    mode: u32,
    /// ESCR in the low byte; the status half is computed.
    escr: u32,
    pub baud: u32,
    fcr: u32,
    fbyte: u32,
    other: std::collections::BTreeMap<u32, u32>,
    tx: VecDeque<u8>,
    tx_due: u64,
    pub rx: VecDeque<u8>,
    /// Bytes waiting outside the chip, delivered at the line rate.
    pub incoming: VecDeque<u8>,
    rx_due: u64,
    /// When the last byte arrived.
    rx_last: u64,
    /// RDRF while FRIIE is on: set at the FIFO's threshold or once the line rests, until it's empty.
    rx_ready: bool,
    // I2C master state.
    bus_active: bool,
    i2c_int: bool,
    stop_seen: bool,
    i2c_due: Option<u64>,
    i2c_data: Vec<u8>,
    pub sent_total: u64,
}

const FTIE: u32 = 1 << 9;
const FDRQ: u32 = 1 << 10;
/// Interrupt for bytes below the receive threshold once the line rests.
const FRIIE: u32 = 1 << 11;

impl Serial {
    pub fn is_i2c(&self) -> bool {
        self.mode & 0xe0 == 0x80
    }

    /// CPU cycles for `bits` at the programmed rate. The serial clock is half the CPU clock.
    fn time(&self, bits: u64) -> u64 {
        2 * (self.baud as u64 & 0x7fff).max(1) * bits + 2 * bits
    }

    fn tx_room(&self) -> bool {
        self.tx.len() < FIFO
    }

    fn fifo_requests(&self) -> bool {
        self.tx.len() <= (self.fbyte & 0xff) as usize
    }

    /// RDRF: there are bytes the firmware should read now.
    fn rx_full(&self) -> bool {
        !self.rx.is_empty() && (self.fcr & FRIIE == 0 || self.rx_ready)
    }

    /// When the line will have rested for eight bits, if bytes wait for that.
    fn rx_rests(&self) -> Option<u64> {
        if self.fcr & FRIIE == 0 || self.rx_ready || self.rx.is_empty() {
            return None;
        }
        let rests = self.rx_last + self.time(8);
        let next_starts = if self.incoming.is_empty() { u64::MAX } else { self.rx_due.saturating_sub(self.byte_time()) };
        (next_starts >= rests).then_some(rests)
    }

    /// Bytes start to arrive on the line now, or after those still arriving.
    pub fn line_in(&mut self, bytes: &[u8], now: u64) {
        if self.incoming.is_empty() {
            self.rx_due = self.rx_due.max(now + self.byte_time());
        }
        self.incoming.extend(bytes);
    }

    /// Like `line_in`, but between bytes that are waiting, as MIDI's clock may go.
    pub fn line_in_next(&mut self, byte: u8, now: u64) {
        if self.incoming.is_empty() {
            return self.line_in(&[byte], now);
        }
        // The first one is already on the line.
        self.incoming.insert(1, byte);
    }

    pub fn wants_dma(&self) -> bool {
        self.fcr & FTIE != 0 && self.tx_room()
    }

    pub fn read(&mut self, off: u32) -> u32 {
        match off {
            0x00 if self.is_i2c() => {
                self.mode & !0x4100 | (self.i2c_int as u32) << 8 | (self.bus_active as u32) << 14
            }
            0x00 => self.mode,
            0x04 => {
                let empty = self.tx.is_empty();
                let rx = if self.is_i2c() { !self.rx.is_empty() } else { self.rx_full() };
                if self.is_i2c() {
                    // IBSR: BB, SPC, TRX, FBT; then SSR.
                    self.bus_active as u32
                        | (self.stop_seen as u32) << 1
                        | (self.bus_active as u32) << 4
                        | ((self.i2c_data.len() == 1) as u32) << 7
                        | (empty as u32 * 3) << 8
                        | (rx as u32) << 10
                } else {
                    self.escr & 0xff | (empty as u32) << 8 | (self.tx_room() as u32) << 9 | (rx as u32) << 10
                }
            }
            0x08 => {
                let b = self.rx.pop_front().unwrap_or(0);
                self.rx_ready &= !self.rx.is_empty();
                b as u32
            }
            0x0c => self.baud,
            0x14 => self.fcr & !FDRQ | if self.fifo_requests() { FDRQ } else { 0 },
            0x18 => self.tx.len() as u32 | (self.rx.len().min(FIFO) as u32) << 8,
            _ => self.other.get(&off).copied().unwrap_or(0),
        }
    }

    pub fn write(&mut self, off: u32, v: u32, now: u64) {
        match off {
            0x00 => {
                if v >> 15 & 1 == 1 && v & 0xe0 != 0x80 {
                    // UPCL: programmable clear. It reads back 0; the other bits still apply.
                    self.tx.clear();
                    self.rx.clear();
                    self.rx_ready = false;
                    self.mode = v & 0x7fff;
                    return;
                }
                let start = v >> 15 & 1 == 1;
                self.mode = v & !0x100;
                if self.is_i2c() {
                    if start && !self.bus_active {
                        self.bus_active = true;
                        self.i2c_data.clear();
                        self.begin_i2c(now);
                    } else if !start && self.bus_active {
                        self.bus_active = false;
                        self.i2c_int = false;
                        self.stop_seen = true;
                    }
                }
            }
            0x04 => self.escr = v & 0xff,
            0x08 => {
                if self.tx.is_empty() && !self.is_i2c() {
                    self.tx_due = now + self.byte_time();
                }
                if self.tx_room() {
                    self.tx.push_back(v as u8);
                }
            }
            0x0c => self.baud = v,
            0x14 => {
                // FCL1, FCL2: FIFO clears. FSEL (bit 8) swaps which FIFO transmits.
                let (tx, rx) = if v >> 8 & 1 == 0 { (4, 8) } else { (8, 4) };
                if v & tx != 0 {
                    self.tx.clear();
                }
                if v & rx != 0 {
                    self.rx.clear();
                    self.rx_ready = false;
                }
                self.fcr = v & !0xc;
            }
            0x18 => self.fbyte = v,
            0x1c if self.is_i2c() && v & 0x100 != 0 => {
                self.i2c_int = false;
                if self.bus_active && !self.tx.is_empty() {
                    self.begin_i2c(now);
                }
            }
            0x24 if self.is_i2c() && v & 1 != 0 => self.stop_seen = false,
            _ => { self.other.insert(off, v); },
        }
    }

    fn byte_time(&self) -> u64 {
        // Clocked modes send 8 bits; UART frames have start and stop bits too.
        self.time(if self.mode & 0xe0 == 0x40 { 8 } else { 10 })
    }

    fn begin_i2c(&mut self, now: u64) {
        self.i2c_due = Some(now + self.time(9 * self.tx.len().max(1) as u64));
    }

    /// The byte an I2C chip sends when it is read. It comes with its address, so without the time it takes: a shortcut
    /// that The Construct OS doesn't mind, not how the hardware does it. It is the only firmware known to read.
    pub fn i2c_answer(&mut self, b: u8) {
        self.rx.push_back(b);
    }

    /// Move time on; returns what left the channel.
    pub fn poll(&mut self, now: u64) -> Vec<Sent> {
        let mut out = vec![];
        if self.is_i2c() {
            if self.i2c_due.is_some_and(|d| now >= d) {
                self.i2c_due = None;
                self.i2c_data.extend(self.tx.drain(..));
                self.i2c_int = true;
                self.sent_total += 1;
                out.push(match self.i2c_data[..] {
                    [address] if address & 1 == 1 => Sent::I2cRead(address),
                    _ => Sent::I2c(self.i2c_data.clone()),
                });
            }
            return out;
        }
        while !self.tx.is_empty() && now >= self.tx_due {
            out.push(Sent::Byte(self.tx.pop_front().unwrap()));
            self.sent_total += 1;
            self.tx_due += self.byte_time();
        }
        while !self.incoming.is_empty() && self.rx.len() < FIFO && now >= self.rx_due {
            // RXE
            if self.mode >> 9 & 1 == 0 {
                self.incoming.clear();
                break;
            }
            self.rx.push_back(self.incoming.pop_front().unwrap());
            // Polls come a little late; that must not add up over a long message.
            let late = now - self.rx_due;
            let on_time = if late < self.byte_time() { self.rx_due } else { now };
            self.rx_last = on_time;
            self.rx_due = on_time + self.byte_time();
            // FBYTE2 is the receive threshold.
            self.rx_ready |= self.rx.len() >= (self.fbyte >> 8 & 0xff).max(1) as usize;
        }
        self.rx_ready |= self.rx_rests().is_some_and(|t| now >= t);
        out
    }

    pub fn next_event(&self) -> u64 {
        if self.is_i2c() {
            return self.i2c_due.unwrap_or(u64::MAX);
        }
        let tx = if self.tx.is_empty() { u64::MAX } else { self.tx_due };
        let rx = if self.incoming.is_empty() { u64::MAX } else { self.rx_due };
        tx.min(rx).min(self.rx_rests().unwrap_or(u64::MAX))
    }

    /// Transmit, receive and status interrupt lines.
    pub fn irqs(&self) -> [bool; 3] {
        if self.is_i2c() {
            let inte = self.mode >> 10 & 1 == 1;
            let cnde = self.mode >> 11 & 1 == 1;
            return [false, false, self.i2c_int && inte || self.stop_seen && cnde];
        }
        let tie = self.mode >> 11 & 1 == 1 && self.tx_room();
        let tbie = self.mode >> 10 & 1 == 1 && self.tx.is_empty();
        let ftie = self.fcr & FTIE != 0 && self.fifo_requests();
        let rie = self.mode >> 12 & 1 == 1 && self.rx_full();
        [tie || tbie || ftie, rie, false]
    }
}

pub fn base(channel: usize) -> u32 {
    (if channel < 10 { 0x4002_1000 } else { 0x4005_3800 }) + channel as u32 * 0x400
}

pub fn channel_at(a: u32) -> Option<(usize, u32)> {
    (0..16).find(|&n| a & !0x3ff == base(n)).map(|n| (n, a & 0x3ff))
}

/// First of the channel's interrupts: transmit, then receive, then status.
pub fn irq(channel: usize) -> usize {
    channel * 4 + if channel < 2 { 0x17 } else { 0xc0 }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A channel set up as the firmware sets up MIDI, and the cycles in a byte.
    fn midi() -> (Serial, u64) {
        let mut s = Serial::default();
        for (off, v) in [(0x00, 0x8000), (0x14, 0xc), (0x14, 0x803), (0x18, 0x2000), (0x0c, 0xb3f), (0x00, 0xb301), (0x00, 0x1301)] {
            s.write(off, v, 0);
        }
        // 10 bits at 31250 a second, at 180 MHz.
        (s, 57_600)
    }

    #[test]
    fn bytes_take_their_time_and_interrupt_once_the_line_rests() {
        let (mut s, byte) = midi();
        s.line_in(&[0x90, 0x24, 0x7f], 1000);
        for n in 1..=3 {
            s.poll(1000 + n * byte - 1);
            assert_eq!(s.rx.len(), n as usize - 1);
            s.poll(1000 + n * byte);
            assert_eq!(s.rx.len(), n as usize);
            assert!(!s.irqs()[1], "more is coming");
        }
        let rests = 1000 + 3 * byte + byte * 8 / 10;
        assert_eq!(s.next_event(), rests);
        s.poll(rests - 1);
        assert!(!s.irqs()[1]);
        s.poll(rests);
        assert!(s.irqs()[1]);
        assert_eq!([s.read(8), s.read(8), s.read(8)], [0x90, 0x24, 0x7f]);
        assert!(!s.irqs()[1]);
        assert_eq!(s.next_event(), u64::MAX);
    }

    #[test]
    fn a_long_message_interrupts_at_the_threshold() {
        let (mut s, byte) = midi();
        s.line_in(&[1; 40], 0);
        // Polled a little late each time, as the machine does.
        for n in 1..=32 {
            assert!(!s.irqs()[1]);
            s.poll(n * byte + 150);
        }
        assert!(s.irqs()[1]);
    }

    #[test]
    fn a_clock_goes_between_the_bytes_of_a_message() {
        let (mut s, byte) = midi();
        s.line_in(&[0x90, 0x24, 0x7f], 0);
        s.line_in_next(0xf8, byte / 2);
        for n in 1..=4 {
            s.poll(n * byte);
        }
        assert_eq!(s.rx, [0x90, 0xf8, 0x24, 0x7f]);
    }
}
