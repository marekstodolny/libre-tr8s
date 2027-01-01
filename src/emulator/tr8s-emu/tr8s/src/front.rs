//! What is on the TR-8S's front panel, by the numbers the firmware uses.
//!
//! Button and knob numbers are the panel MCU's message ids; LED numbers index the firmware's own
//! table of driver outputs. See docs/hardware.md.

pub const TRACKS: [&str; 11] = ["BD", "SD", "LT", "MT", "HT", "RS", "HC", "CH", "OH", "CC", "RC"];

/// Buttons on the panel MCU's matrix. The steps are 0 to 15 and variations A to H 16 to 23.
pub const BUTTONS: [(&str, u8); 0x39] = {
    let mut b = [("", 0u8); 0x39];
    let names = [
        "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "A", "B", "C", "D",
        "E", "F", "G", "H", "BD", "SD", "LT", "MT", "HT", "RS", "HC", "CH", "OH", "CC", "RC", "ACCENT", "START",
        "MUTE", "MANUAL TRIG", "AUTO FILL IN", "MASTER FX", "UTILITY", "COPY", "CTRL SELECT", "SAMPLE", "INST", "KIT",
        "ENTER", "WRITE", "PTN SELECT", "TR-REC", "MOTION REC", "MOTION ON", "SUB", "LAST", "INST PLAY", "INST REC",
    ];
    let mut i = 0;
    while i < 0x39 {
        b[i] = (names[i], i as u8);
        i += 1;
    }
    b
};

pub const STEP: u8 = 0;
pub const VARIATION: u8 = 0x10;
pub const TRACK: u8 = 0x18;
pub const ACCENT: u8 = 0x23;
pub const START: u8 = 0x24;
pub const MUTE: u8 = 0x25;
pub const MANUAL_TRIG: u8 = 0x26;
pub const AUTO_FILL: u8 = 0x27;
pub const MASTER_FX: u8 = 0x28;
pub const UTILITY: u8 = 0x29;
pub const COPY: u8 = 0x2a;
pub const CTRL_SELECT: u8 = 0x2b;
pub const SAMPLE: u8 = 0x2c;
pub const INST: u8 = 0x2d;
pub const KIT: u8 = 0x2e;
pub const ENTER: u8 = 0x2f;
pub const WRITE: u8 = 0x30;
pub const PTN_SELECT: u8 = 0x31;
pub const TR_REC: u8 = 0x32;
pub const MOTION_REC: u8 = 0x33;
pub const MOTION_ON: u8 = 0x34;
pub const SUB: u8 = 0x35;
pub const LAST: u8 = 0x36;
pub const INST_PLAY: u8 = 0x37;
pub const INST_REC: u8 = 0x38;
/// SHIFT and CLEAR are wired to the main CPU instead (0x4002621C bits 17 and 18).
pub const SHIFT: u8 = 0x40;
pub const CLEAR: u8 = 0x41;

pub fn button_name(id: u8) -> String {
    match id {
        SHIFT => "SHIFT".into(),
        CLEAR => "CLEAR".into(),
        _ => BUTTONS.iter().find(|b| b.1 == id).map_or_else(|| id.to_string(), |b| b.0.into()),
    }
}

pub fn button_named(name: &str) -> Option<u8> {
    let want = name.replace(['_', '-'], " ").to_uppercase();
    match want.as_str() {
        "SHIFT" => return Some(SHIFT),
        "CLEAR" => return Some(CLEAR),
        _ => {}
    }
    BUTTONS.iter().find(|b| b.0.replace('-', " ") == want).map(|b| b.1)
}

/// Fader and knobs of each track: LEVEL, CTRL, DECAY, TUNE.
pub const LANES: [[u8; 4]; 11] = [
    [0x00, 0x01, 0x02, 0x05],
    [0x03, 0x0c, 0x0e, 0x0f],
    [0x09, 0x0d, 0x0a, 0x0b],
    [0x08, 0x11, 0x12, 0x15],
    [0x10, 0x1d, 0x1f, 0x1e],
    [0x13, 0x1a, 0x1b, 0x2e],
    [0x19, 0x2a, 0x2d, 0x2f],
    [0x18, 0x29, 0x28, 0x2b],
    [0x21, 0x27, 0x26, 0x24],
    [0x20, 0x23, 0x25, 0x22],
    [0x35, 0x31, 0x30, 0x33],
];
pub const K_ACCENT: u8 = 0x04;
pub const K_EXT_IN: u8 = 0x06;
pub const K_VOLUME: u8 = 0x07;
pub const K_DELAY_LEVEL: u8 = 0x14;
pub const K_DELAY_FEEDBACK: u8 = 0x16;
pub const K_REVERB: u8 = 0x17;
pub const K_DELAY_TIME: u8 = 0x1c;
pub const K_MASTER_FX: u8 = 0x2c;
pub const K_SHUFFLE: u8 = 0x32;
/// A six-way switch: 0 to 5 for 32, 16, 12, 8, 4 and 2 bars.
pub const K_FILL_IN: u8 = 0x34;

pub const LEDS: usize = 172;

/// A colour LED's three numbers, or one number for a single-colour LED.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Led {
    One(u8),
    RedGreen(u8, u8),
    Rgb(u8, u8, u8),
}

pub fn step_led(n: usize) -> Led {
    let n = n as u8;
    Led::Rgb(44 + n, 60 + n, 76 + n)
}

/// The two lights in a track's fader, upper and lower.
pub fn fader_leds(track: usize) -> [Led; 2] {
    let t = track as u8;
    [Led::Rgb(101 + t, 112 + t, 123 + t), Led::Rgb(134 + t, 145 + t, 156 + t)]
}

/// The light in or beside a button, if it has one.
pub fn button_led(button: u8) -> Option<Led> {
    Some(match button {
        0..=0x0f => step_led(button as usize),
        0x10..=0x17 => Led::RedGreen(button - 0x10 + 10, button - 0x10 + 18),
        0x18..=0x22 => Led::One(button - 0x18 + 33),
        ACCENT => Led::One(29),
        START => Led::Rgb(26, 27, 28),
        MUTE => Led::One(100),
        MANUAL_TRIG => Led::One(32),
        AUTO_FILL => Led::One(31),
        MASTER_FX => Led::One(30),
        UTILITY => Led::One(99),
        COPY => Led::One(98),
        CTRL_SELECT => Led::One(97),
        SAMPLE => Led::One(96),
        INST => Led::One(95),
        KIT => Led::One(94),
        ENTER => Led::One(93),
        WRITE => Led::One(92),
        PTN_SELECT => Led::One(9),
        TR_REC => Led::One(8),
        MOTION_REC => Led::One(7),
        MOTION_ON => Led::One(6),
        SUB => Led::One(5),
        LAST => Led::One(4),
        INST_PLAY => Led::One(3),
        INST_REC => Led::One(2),
        SHIFT => Led::One(0),
        CLEAR => Led::One(1),
        _ => return None,
    })
}

/// The four lights around the tempo display: lower left, lower right, upper left, upper right.
pub const TEMPO_LEDS: [u8; 4] = [167, 168, 169, 170];
pub const PAD_LED: u8 = 171;

/// Which output of the light driver each LED is on, for firmware without a table that `find_led_table` knows. It is
/// how the panel is wired, in the order of v3.00's own numbers.
///
/// Confirmed by v3.00, whose table a test compares with this. The Construct OS lights the panel through it, too.
fn wiring() -> Vec<u8> {
    let mut w = vec![0xbd, 0xad, 0x7e, 0x8e, 0x7d, 0xbe, 0xae, 0x9e, 0x8d, 0x9d];
    // Variations, red then green.
    w.extend((0..8).map(|n| 0xbb - 0x10 * n));
    w.extend((0..8).map(|n| 0xbc - 0x10 * n));
    // START, then ACCENT, MASTER FX, AUTO FILL IN and MANUAL TRIG.
    w.extend([0x95, 0xa5, 0xb5, 0x5d, 0x4d, 0x5e, 0x4e]);
    // Tracks.
    w.extend((0..11).map(|n| 0xb4 - 0x10 * n));
    // Steps: red, green, blue.
    for colour in 0..3 {
        w.extend((0..16).map(|n| 0x30 * (3 - n % 4) + n / 4 + 0x10 * colour));
    }
    w.extend([0x2c, 0x2d, 0x2e, 0x1c, 0x1d, 0x1e, 0x0c, 0x0d, 0x04]);
    // The upper light in each fader, red, green and blue, then the lower.
    for (even, odd) in [(0x65, 0x05), (0x75, 0x15), (0x85, 0x25), (0x35, 0x96), (0x45, 0xa6), (0x55, 0xb6)] {
        w.extend((0..11).map(|n| if n % 2 == 0 { even } else { odd } + n / 2));
    }
    // Around the tempo display, and the pad.
    w.extend([0x1a, 0x1b, 0x2a, 0x0b, 0x0a]);
    w
}

/// Finds the firmware's LED-to-driver-output table by its first entries, or gives the panel's wiring.
pub fn find_led_table(image: &[u8]) -> Vec<u8> {
    const FIRST: [u8; 16] = [0xbd, 0, 0xad, 0, 0x7e, 0, 0x8e, 0, 0x7d, 0, 0xbe, 0, 0xae, 0, 0x9e, 0];
    image
        .windows(16)
        .position(|w| w == FIRST)
        .and_then(|at| image.get(at..at + 2 * LEDS))
        .map(|t| t.chunks(2).map(|c| c[0]).collect())
        .unwrap_or_else(wiring)
}
