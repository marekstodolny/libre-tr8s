//! The front panel: the STM32 that scans keys, encoders, knobs and faders and drives the tempo
//! display. This stands in for it, and sends and accepts the same messages.

const RESET_TO_GREETING_MS: u64 = 5;
const HEARTBEAT_MS: u64 = 100;
/// The version the v3.00 image asks for; anything else starts a panel update.
const VERSION: u8 = 100;
const BUILD: u8 = 18;

pub const BUTTONS: usize = 0x39;
pub const VALUES: usize = 0x36;

#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub struct Digit {
    /// Segments a to g in bits 0 to 6, decimal point in bit 7.
    pub segments: u8,
    /// 0 off, 1 steady, 2 slow blink, 3 fast blink.
    pub mode: u8,
    pub point_mode: u8,
}

/// The panel's characters: 0 to F, top, middle and bottom bar, blank, all those with a point, and single segments.
///
/// Confirmed by v3.00, whose panel image a test compares with this. Guess: that the panel already has them when the main
/// firmware brings no panel image, as The Construct OS doesn't.
fn glyphs() -> Vec<u8> {
    const PLAIN: [u8; 20] = [
        0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x27, 0x7f, 0x6f, 0x77, 0x7c, 0x39, 0x5e, 0x79, 0x71, 0x01, 0x40, 0x08, 0,
    ];
    PLAIN.into_iter().chain(PLAIN.map(|g| g | 0x80)).chain((0..7).map(|n| 1 << n)).collect()
}

#[cfg_attr(feature = "probe", derive(Clone))]
pub struct Panel {
    /// Milliseconds in CPU cycles.
    ms: u64,
    pub buttons: [bool; BUTTONS],
    /// Knob and fader positions as the panel reports them, 0 to 255.
    pub values: [u8; VALUES],
    pub digits: [Digit; 4],
    pub brightness: u8,
    /// Segment shapes by character number, from the panel image inside the firmware if it has one.
    pub glyphs: Vec<u8>,
    message: Vec<u8>,
    greeting: Option<u64>,
    heartbeat: Option<u64>,
    pub to_host: Vec<u8>,
    pub from_host: u64,
    pub unknown: Vec<[u8; 4]>,
}

impl Panel {
    pub fn new(cpu_hz: u64) -> Self {
        let mut values = [0x80; VALUES];
        values[0x34] = 0;
        Panel {
            ms: cpu_hz / 1000,
            buttons: [false; BUTTONS],
            values,
            digits: Default::default(),
            brightness: 100,
            glyphs: glyphs(),
            message: vec![],
            greeting: None,
            heartbeat: None,
            to_host: vec![],
            from_host: 0,
            unknown: vec![],
        }
    }

    /// Take the segment table from the panel image that the firmware carries for updates.
    pub fn find_glyphs(&mut self, image: &[u8]) {
        const DIGITS: [u8; 10] = [0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x27, 0x7f, 0x6f];
        if let Some(at) = image.windows(10).position(|w| w == DIGITS) {
            self.glyphs = image[at..(at + 0x2f).min(image.len())].to_vec();
        }
    }

    pub fn reset(&mut self, low: bool, now: u64) {
        self.message.clear();
        self.heartbeat = None;
        self.greeting = (!low).then_some(now + RESET_TO_GREETING_MS * self.ms);
    }

    fn greet(&mut self) {
        self.to_host.extend([0xb1, VERSION >> 7, VERSION & 0x7f, 0xb0, BUILD >> 7, BUILD & 0x7f]);
        // The chip's serial number, a nibble at a time. Ours is zero.
        for n in 0..24 {
            self.to_host.extend([0xe0, n, 0]);
        }
        self.to_host.extend([0xb2, 0, 0, 0xff]);
    }

    pub fn receive(&mut self, b: u8, now: u64) {
        self.from_host += 1;
        if b >= 0x80 {
            self.message.clear();
        } else if self.message.is_empty() {
            return;
        }
        self.message.push(b);
        let &[op, x, y, z] = self.message.as_slice() else { return };
        self.message.clear();
        match op {
            0xff => {
                self.greet();
                self.heartbeat = Some(now + HEARTBEAT_MS * self.ms);
            }
            0xfa => {
                for id in 0..BUTTONS {
                    self.to_host.extend([0x80, id as u8, self.buttons[id] as u8]);
                }
            }
            0xfb => (0..VALUES).for_each(|id| self.send_value(id)),
            0xb0 => self.brightness = y,
            0xe0 => {
                if let (d @ 0..4, Some(&segments)) = (x as usize & 3, self.glyphs.get(y as usize)) {
                    let mode = x >> 4 & 3;
                    let point = x >> 2 & 3;
                    self.digits[d] = Digit { segments, mode, point_mode: if point != 0 { point } else { mode } };
                }
            }
            // Pad sensitivity.
            0xc0 => {}
            _ => self.unknown.push([op, x, y, z]),
        }
    }

    fn send_value(&mut self, id: usize) {
        let v = self.values[id];
        self.to_host.extend([0x90 | v >> 7, id as u8, v & 0x7f]);
    }

    pub fn button(&mut self, id: usize, down: bool) {
        if id < BUTTONS && self.buttons[id] != down {
            self.buttons[id] = down;
            self.to_host.extend([0x80, id as u8, down as u8]);
        }
    }

    pub fn value(&mut self, id: usize, v: u8) {
        if id < VALUES && self.values[id] != v {
            self.values[id] = v;
            self.send_value(id);
        }
    }

    /// 0 is the value encoder, 1 is tempo.
    pub fn encoder(&mut self, id: usize, delta: i8) {
        if delta != 0 {
            self.to_host.extend([0x92, id as u8, (0x40 + delta.clamp(-0x3f, 0x3f)) as u8]);
        }
    }

    /// The trigger pad: 0 is released.
    pub fn pad(&mut self, force: u8) {
        self.to_host.extend([0xa0, 0, if force > 0 { 0x7f } else { 0 }]);
        self.to_host.extend([0xa2 | force >> 7, 0, force & 0x7f]);
    }

    pub fn poll(&mut self, now: u64) {
        if self.greeting.is_some_and(|t| now >= t) {
            self.greeting = None;
            self.greet();
            self.heartbeat = Some(now + HEARTBEAT_MS * self.ms);
        }
        if self.heartbeat.is_some_and(|t| now >= t) {
            self.heartbeat = Some(now + HEARTBEAT_MS * self.ms);
            self.to_host.push(0xfe);
        }
    }

    pub fn next_event(&self) -> u64 {
        self.greeting.unwrap_or(u64::MAX).min(self.heartbeat.unwrap_or(u64::MAX))
    }

    /// Whether a blinking part shows at `now`: slow and fast blink patterns of eight steps.
    pub fn lit(&self, mode: u8, now: u64) -> bool {
        let step = now / (125 * self.ms) % 8;
        [0u8, 0xff, 0xcc, 0xaa][mode as usize & 3] >> step & 1 == 1
    }

    /// Segments showing now, by digit.
    pub fn display(&self, now: u64) -> [u8; 4] {
        self.digits.map(|d| {
            let body = if self.lit(d.mode, now) { d.segments & 0x7f } else { 0 };
            body | if self.lit(d.point_mode, now) { d.segments & 0x80 } else { 0 }
        })
    }
}
