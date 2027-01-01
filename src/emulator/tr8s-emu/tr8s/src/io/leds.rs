//! The LED driver: an I2C chip with IS31FL3733-style commands on serial channel 0.
//!
//! Writes are (register, value...) at address 0xA0. 0xFE = 0xC5 unlocks the page register 0xFD.
//! Page 0 holds on/off bits, page 1 brightness, page 2 breathing modes, page 3 configuration.
//! A read at 0xA1 gives the register that the last write named.
//!
//! Confirmed by The Construct OS: 0xFE reads 0xC5 once unlocked, and 0 after the page register is written. It checks both
//! at the start, and leaves the lights alone if either is wrong. v3.00 wasn't seen to read. Guess: what other registers
//! read as, which here is what was written.

pub struct Leds {
    unlocked: bool,
    page: u8,
    /// The register the last write named, for a read.
    named: u8,
    pub on: [u8; 24],
    pub pwm: [u8; 192],
    pub mode: [u8; 192],
    pub config: [u8; 32],
    pub writes: u64,
}

impl Default for Leds {
    fn default() -> Self {
        Leds { unlocked: false, page: 0, named: 0, on: [0; 24], pwm: [0; 192], mode: [0; 192], config: [0; 32], writes: 0 }
    }
}

impl Leds {
    /// A bus write, without the address byte.
    pub fn write(&mut self, bytes: &[u8]) {
        let Some((&reg, data)) = bytes.split_first() else { return };
        self.writes += 1;
        self.named = reg;
        for (i, &v) in data.iter().enumerate() {
            let r = reg.wrapping_add(i as u8);
            match r {
                0xfe => self.unlocked = v == 0xc5,
                0xfd => {
                    if std::mem::take(&mut self.unlocked) {
                        self.page = v;
                    }
                }
                _ => match self.page {
                    0 if (r as usize) < 24 => self.on[r as usize] = v,
                    1 if (r as usize) < 192 => self.pwm[r as usize] = v,
                    2 if (r as usize) < 192 => self.mode[r as usize] = v,
                    3 if (r as usize) < 32 => self.config[r as usize] = v,
                    _ => {}
                },
            }
        }
    }

    /// A bus read of one byte.
    pub fn read(&self) -> u8 {
        let r = self.named as usize;
        match (r, self.page) {
            (0xfe, _) => if self.unlocked { 0xc5 } else { 0 },
            (_, 0) => self.on.get(r).copied().unwrap_or(0),
            (_, 1) => self.pwm.get(r).copied().unwrap_or(0),
            (_, 2) => self.mode.get(r).copied().unwrap_or(0),
            (_, 3) => self.config.get(r).copied().unwrap_or(0),
            _ => 0,
        }
    }

    /// Brightness of an output, 0 to 255.
    pub fn level(&self, n: usize) -> u8 {
        if self.config[0] & 1 == 1 && self.on[n / 8] >> (n % 8) & 1 == 1 { self.pwm[n] } else { 0 }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_lock_shows_when_read_and_closes_with_the_next_page() {
        let mut leds = Leds::default();
        leds.write(&[0xfe, 0xc5]);
        leds.write(&[0xfe]);
        assert_eq!(leds.read(), 0xc5);
        leds.write(&[0xfd, 1]);
        leds.write(&[0xfe]);
        assert_eq!(leds.read(), 0);
        leds.write(&[0x30, 77]);
        assert_eq!(leds.read(), 77);
    }
}
