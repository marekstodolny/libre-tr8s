//! The TR-8S front panel. Every control sits where it does on the instrument, measured from a
//! top-down photo, and the whole face scales with the window. Lights and displays show what the
//! firmware set; controls send what the panel would.
use crate::App;
use crate::engine::{Command, Frame};
use crate::hands::{By, PAD};
use crate::keys;
use crate::lcd;
use crate::moves::{self, Part};
use crate::theme::*;
use rune::{Color, El, Key, KeyEvent, LineCap, Path, Phase, Shape, ShapeGradient, TextStyle, WheelEvent, canvas_with, col, el, hex, row};
use std::f32::consts::{FRAC_PI_2, TAU};
use tr8s_emu::front::{self, Led};

/// Room the panel needs for its smallest lettering to stay readable.
pub const MIN: (f32, f32) = (1080.0, 646.0);

/// Centres of the eleven track strips, which the row of effect controls above them shares.
const STRIP: [f32; 11] = [446.0, 518.5, 591.0, 663.5, 736.0, 808.5, 881.0, 953.5, 1026.0, 1098.5, 1171.0];
const STRIP_WIDTH: f32 = 72.5;
const STEP_X: f32 = 398.0;
const STEP_GAP: f32 = 67.6;
const FADER_TOP: f32 = 508.0;
const FADER_HEIGHT: f32 = 158.0;
/// A fader's cap.
const CAP: [f32; 2] = [48.0, 32.0];
/// How big VALUE and TEMPO are, and SHUFFLE.
const DIALS: [f32; 2] = [52.0, 76.0];
const SHUFFLE: f32 = 42.0;

/// Places the panel in the window. Positions are the photo's pixels.
#[derive(Clone, Copy)]
pub struct Board {
    /// Size of one unit; controls keep their shape.
    s: f32,
    /// Spacing, which may open up a little to use a window of another shape.
    x: f32,
    y: f32,
    left: f32,
    top: f32,
}

const AREA: [f32; 4] = [205.0, 156.0, 1272.0, 762.0];

impl Board {
    pub fn new(width: f32, height: f32) -> Self {
        let (x, y) = (width / AREA[2], height / AREA[3]);
        let s = x.min(y);
        let (x, y) = (x.min(s * 1.12), y.min(s * 1.12));
        Board { s, x, y, left: (width - AREA[2] * x) / 2.0, top: (height - AREA[3] * y) / 2.0 }
    }

    pub fn scale(self) -> f32 {
        self.s
    }

    fn at(self, x: f32, y: f32) -> [f32; 2] {
        [self.left + (x - AREA[0]) * self.x, self.top + (y - AREA[1]) * self.y]
    }

    /// Puts something of a given size, in units, with its centre at a point.
    fn put(self, x: f32, y: f32, w: f32, h: f32, e: El) -> El {
        let [cx, cy] = self.at(x, y);
        e.absolute(cx - w * self.s / 2.0, cy - h * self.s / 2.0).size(w * self.s, h * self.s)
    }

    fn style(self, size: f32, weight: f32) -> TextStyle {
        TextStyle::new(size * self.s, weight).family(SYSTEM).variations("'wdth' 82").lh(size * self.s * 1.12)
    }

    /// Lettering printed on the panel.
    fn print(self, x: f32, y: f32, size: f32, color: Color, value: &str) -> El {
        self.put(x, y, 130.0, size * 1.3, el().center().child(t(value, self.style(size, 600.0), color)).a11y_hidden())
    }
}

fn c(s: &str) -> Color {
    hex(s).expect("colour literal")
}

pub fn view(app: &App, frame: &Frame, _: Ui, width: f32, height: f32) -> El {
    // The instrument is black, whatever the window around it looks like.
    let ui = Ui::new(true);
    let b = Board::new(width, height);
    el().key("panel")
        // What is printed is drawn for the new size at once, so everything else has to move with it.
        .instant_changes()
        .w(width)
        .h(height)
        .fill(c("#121315"))
        .child(printing(b).absolute(0.0, 0.0).size(width, height))
        .children(lettering(b))
        .children(left(app, frame, ui, b))
        .children(effects(app, frame, ui, b))
        .children(tracks(app, frame, ui, b))
        .children(right(app, frame, ui, b))
        .children(steps(app, frame, ui, b))
        .children(moves::rings(app, b))
        .children(if app.labels { labels(b) } else { vec![] })
}

// ---- Keys ------------------------------------------------------------------------------------

/// Height of the hints below the panel.
pub const HINT: f32 = 56.0;

pub fn hint_height(app: &App) -> f32 {
    if app.labels { HINT } else { 0.0 }
}

const CHIP: &str = "#ffc83d";

/// What the keyboard can do from here: in general, or with what is held down.
pub fn hint(app: &App, _: Ui) -> El {
    let ui = Ui::new(true);
    let word = |s: &str| t(s.to_string(), SMALL, ui.ink);
    let chip = |s: String| el().h(14.0).px(4.0).center().radius(3.0).fill(c(CHIP)).child(t(s, SMALL_STRONG, c("#141517")));
    let mut line = row().key("hint").w_full().h(HINT).px(12.0).center_y().flex_wrap().gap(3.0).fill(c("#1c1e21")).role("status");
    let down = app.hands.down();
    let mut combos = keys::next(&down).peekable();
    if !down.is_empty() && combos.peek().is_some() {
        line = line.child(t(format!("{} +", down.iter().map(|&id| front::button_name(id)).collect::<Vec<_>>().join(" + ")), SMALL_STRONG, ui.ink));
        for combo in combos {
            let key = match combo.then {
                keys::Part::Knob(name, _) => name.into(),
                keys::Part::AnyKnob => "knob".into(),
                part => part.key(),
            };
            let item = row().center_y().gap(4.0).pr(9.0).child(chip(key)).child(word(combo.brief));
            line = line.child(if combo.when.is_empty() { item } else { item.help(format!("When: {}", combo.when)) });
        }
        return line;
    }
    for (key, what) in [
        ("↑↓", "VALUE"),
        ("←→", "TEMPO"),
        ("⌥ arrows", "pick a knob or fader, then ↑↓ to turn it"),
        ("esc", "let go of a held button or a knob"),
        ("⌘L", "or right-click: keep a button held down"),
        ("⌘K", "hide the keys"),
    ] {
        line = line.child(row().center_y().gap(4.0).pr(9.0).child(chip(key.into())).child(word(what)));
    }
    line.child(word("Hold any button to see what goes with it."))
}

/// Centre and size of every button, in units.
pub fn button_places() -> Vec<(u8, [f32; 2], [f32; 2])> {
    let mut out: Vec<_> = LEFT.iter().chain(&TOP).chain(&RIGHT).map(|k| (k.0, k.1, k.2)).collect();
    out.push((front::START, START_AT, START_SIZE));
    out.push((PAD, PAD_AT, PAD_SIZE));
    out.extend((0..8).map(|n| (front::VARIATION + n, variation_at(n.into()), VARIATION_SIZE)));
    out.extend((0..11).map(|n| (front::TRACK + n, [STRIP[n as usize], 718.5], [44.0, 28.0])));
    out.extend((0..16).map(|n| (front::STEP + n, step_at(n), STEP_SIZE)));
    out
}

fn labels(b: Board) -> Vec<El> {
    let chip = |x: f32, y: f32, text: &str| {
        // Never smaller than can be read, however small the panel.
        let size = (11.5 * b.s).max(10.5);
        let faint = text.chars().all(|c| c.is_ascii_punctuation());
        let style = TextStyle::new(size, if faint { 900.0 } else { 750.0 }).family(SYSTEM).lh(size * 1.2);
        let [w, h] = [size * (0.66 * text.chars().count() as f32 + 0.62), size * 1.4];
        let [cx, cy] = b.at(x, y);
        el().absolute(cx - w / 2.0, cy - h / 2.0).size(w, h).radius(size * 0.28).center().fill(c(CHIP)).border(1.0, c("#141517")).inert().a11y_hidden().child(t(text.to_string(), style, c("#141517")))
    };
    let mut out = vec![];
    for (id, [x, y], [w, h]) in button_places() {
        let Some(text) = keys::label(id) else { continue };
        let (x, y) = match id {
            // Clear of the lettering above them, or of their own.
            front::MOTION_ON | front::MOTION_REC => (x + w / 2.0 + 4.0, y),
            front::MANUAL_TRIG => (x + w / 2.0 + 3.0, y - h / 2.0 - 3.0),
            // On the lamps and the pad there is room inside; elsewhere it sits on the corner.
            _ if h > 60.0 => (x, y + h / 2.0 - 13.0),
            _ if h > 45.0 => (x, y),
            _ => (x + w / 2.0 - 1.0, y - h / 2.0 + 1.0),
        };
        out.push(chip(x, y, &text));
    }
    out.push(chip(1419.0, 308.0, "↑↓"));
    out.push(chip(1310.0, 603.0, "←→"));
    out
}

/// Everything that turns or slides, by its key in the view, and where it is.
pub fn turning() -> Vec<(String, [f32; 2])> {
    use front::*;
    let knob = |id: u8, at| (format!("knob-{id:02x}"), at);
    let mut out = vec![knob(K_VOLUME, [268.0, 212.0]), knob(K_EXT_IN, [341.0, 212.0]), knob(K_SHUFFLE, [1419.0, 549.0])];
    out.extend([(K_ACCENT, 0), (K_REVERB, 2), (K_DELAY_LEVEL, 3), (K_DELAY_TIME, 4), (K_DELAY_FEEDBACK, 5), (K_MASTER_FX, 7)].map(|(id, n)| knob(id, [STRIP[n], 212.0])));
    out.push(("fill-in".into(), [STRIP[9], 214.0]));
    out.extend([("dial-0".into(), [1419.0, 308.0]), ("dial-1".into(), [1310.0, 603.0])]);
    for (n, x) in STRIP.into_iter().enumerate() {
        out.extend([(3, 311.0), (2, 383.5), (1, 456.0)].map(|(lane, y)| knob(LANES[n][lane], [x, y])));
        out.push((format!("fader-{n}"), [x, FADER_TOP + FADER_HEIGHT / 2.0]));
    }
    out
}

/// The box around a control as it stands, in the panel's points, and how round its corners are. A fader's is its cap.
pub fn outline(app: &App, b: Board, part: Part) -> Option<([f32; 4], f32)> {
    let around = |[x, y]: [f32; 2], [w, h]: [f32; 2], radius: f32| {
        let [x, y] = b.at(x, y);
        let [w, h] = [w * b.s, h * b.s];
        ([x - w / 2.0, y - h / 2.0, w, h], radius * b.s)
    };
    let turning = |key: &str| turning().into_iter().find(|t| t.0 == key).map(|t| t.1);
    match part {
        Part::Button(id) => {
            let (_, at, size) = button_places().into_iter().find(|p| p.0 == id)?;
            Some(around(at, size, if size[0] == size[1] { size[0] / 2.0 } else { 3.5 }))
        }
        Part::Dial(which) => Some(around(turning(&format!("dial-{which}"))?, [DIALS[which]; 2], DIALS[which] / 2.0)),
        Part::Value(front::K_FILL_IN) => Some(around(turning("fill-in")?, [42.0; 2], 21.0)),
        Part::Value(id) => {
            let Some(track) = front::LANES.iter().position(|lanes| lanes[0] == id) else {
                let size = if id == front::K_SHUFFLE { SHUFFLE } else { 46.0 };
                return Some(around(turning(&format!("knob-{id:02x}"))?, [size; 2], size / 2.0));
            };
            let [x, top] = b.at(STRIP[track], FADER_TOP);
            let cap = CAP.map(|n| n * b.s);
            let y = top + (1.0 - f32::from(app.values[id as usize]) / 255.0) * (FADER_HEIGHT * b.y - cap[1]);
            Some(([x - cap[0] / 2.0, y, cap[0], cap[1]], 2.5 * b.s))
        }
    }
}

/// The knob or fader next to the one that has the arrows, or the first one.
pub fn beside(from: Option<&str>, way: &Key) -> Option<String> {
    let all = turning();
    let Some(&(_, [x, y])) = all.iter().find(|k| Some(k.0.as_str()) == from) else {
        return Some(format!("knob-{:02x}", front::K_ACCENT));
    };
    let ahead = |[a, b]: [f32; 2]| match way {
        Key::Right => (a - x, (b - y).abs()),
        Key::Left => (x - a, (b - y).abs()),
        Key::Down => (b - y, (a - x).abs()),
        _ => (y - b, (a - x).abs()),
    };
    let far = |at| {
        let (along, across) = ahead(at);
        along + 2.5 * across
    };
    all.iter().filter(|k| ahead(k.1).0 > 20.0).min_by(|a, b| far(a.1).total_cmp(&far(b.1))).map(|k| k.0.clone())
}

// ---- Printing --------------------------------------------------------------------------------

const PRINT: &str = "#e9ebee";
const PRINT_DIM: &str = "#9a9fa7";

/// The rules, boxes and dots printed on the face.
fn printing(b: Board) -> El {
    canvas_with(move |[w, h], _| {
        let (white, grey, soft) = (c(PRINT), c("#5b5f66"), c("#4a4e54"));
        let mut s = Shape::new().rect_gradient([0.0, 0.0, w, h], ShapeGradient::vertical(c("#1a1b1e"), c("#0d0e0f")));
        let line = |s: Shape, x0: f32, y0: f32, x1: f32, y1: f32, width: f32, color: Color| {
            s.line(b.at(x0, y0), b.at(x1, y1), width * b.s, LineCap::Butt, color)
        };
        let bar = |s: Shape, x: f32, y: f32, w: f32, h: f32, color: Color| {
            let [cx, cy] = b.at(x, y);
            s.rounded_rect([cx - w * b.s / 2.0, cy - h * b.s / 2.0, w * b.s, h * b.s], 1.5 * b.s, color)
        };
        for x in [410.5, 1207.5] {
            s = line(s, x, 173.0, x, 263.0, 2.5, white);
            s = line(s, x, 284.0, x, 732.0, 2.5, white);
        }
        for x in [555.0, 627.5, 845.0, 990.0] {
            s = line(s, x, 173.0, x, 263.0, 1.2, white);
        }
        for x in [555.0, 772.0, 917.0, 1062.0] {
            s = line(s, x, 284.0, x, 732.0, 1.2, grey);
        }
        for x in STRIP {
            s = bar(s, x, 273.5, STRIP_WIDTH - 6.0, 13.0, white);
        }
        // CTRL SELECT chooses what the CTRL row does.
        s = line(s, STRIP[0], 461.0, 1273.0, 461.0, 1.2, grey);
        s = line(s, 1273.0, 461.5, 1273.0, 452.0, 1.2, grey);
        // Outlined second functions.
        for (x, y, w) in [
            (260.0, 415.5, 74.0), (267.0, 529.5, 46.0), (881.0, 240.5, 46.0), (1026.0, 240.5, 46.0), (1346.0, 336.5, 64.0),
            (1273.0, 402.5, 46.0), (1346.0, 402.5, 46.0), (1419.0, 402.5, 46.0), (1382.0, 468.5, 120.0),
        ] {
            s = bar(s, x, y, w, 15.0, grey);
            s = bar(s, x, y, w - 2.0, 13.0, c("#141517"));
        }
        s = line(s, 241.0, 484.0, 241.0, 490.0, 1.2, white);
        s = line(s, 370.0, 484.0, 370.0, 490.0, 1.2, white);
        s = line(s, 240.5, 484.0, 282.0, 484.0, 1.2, white);
        s = line(s, 329.0, 484.0, 370.5, 484.0, 1.2, white);
        s = line(s, STRIP[9], 694.5, 1115.0, 694.5, 1.2, grey);
        s = line(s, 1154.0, 694.5, STRIP[10], 694.5, 1.2, grey);
        for x in [STRIP[9], STRIP[10]] {
            s = line(s, x, 694.0, x, 700.0, 1.2, grey);
        }
        // How the sixteen steps divide at each scale.
        for (row, every) in [202.8_f32, 404.5, 269.5, 538.0].into_iter().enumerate() {
            let y = 744.5 + 7.7 * row as f32;
            let mut x = 374.0;
            while x < 1430.0 {
                s = line(s, x, y, (x + every - 16.5).min(1435.5), y, 3.0, soft);
                x += every;
            }
        }
        // Second functions of the last steps.
        let step = |n: f32| STEP_X + STEP_GAP * (n - 1.0);
        for (from, to) in [(step(12.0) - 28.0, 1158.0), (1190.0, step(13.0) + 28.0), (step(14.0) - 28.0, 1322.0), (1364.0, step(16.0) + 28.0)] {
            s = line(s, from, 894.0, to, 894.0, 1.2, soft);
        }
        bar(s, 280.0, 892.5, 74.0, 14.0, white)
    })
    .a11y_hidden()
}

fn lettering(b: Board) -> Vec<El> {
    let (white, dim, black) = (c(PRINT), c(PRINT_DIM), c("#0c0d0e"));
    let mut out = Vec::new();
    let mut say = |x: f32, y: f32, size: f32, color: Color, value: &str| out.push(b.print(x, y, size, color, value));
    for (x, y, title) in [
        (268.0, 177.0, "VOLUME"), (341.0, 177.0, "EXT IN"), (483.0, 177.0, "ACCENT"), (591.0, 177.0, "REVERB"),
        (736.0, 177.0, "DELAY"), (917.0, 177.0, "MASTER FX"), (1034.0, 177.0, "AUTO FILL IN"), (1418.0, 269.0, "VALUE"),
        (1418.0, 515.0, "SHUFFLE"), (1310.0, 540.0, "TEMPO"), (305.5, 483.0, "MOTION"),
    ] {
        say(x, y, 12.0, white, title);
    }
    for (n, caption) in [(0, "LEVEL"), (2, "LEVEL"), (3, "LEVEL"), (4, "TIME"), (5, "FEEDBACK"), (7, "CTRL")] {
        say(STRIP[n], 247.0, 11.0, white, caption);
    }
    const NAMES: [&str; 11] = [
        "BASS DRUM", "SNARE DRUM", "LOW TOM", "MID TOM", "HIGH TOM", "RIM SHOT", "HAND CLAP", "CLOSED HIHAT", "OPEN HIHAT", "CRASH CYMBAL",
        "RIDE CYMBAL",
    ];
    for (x, name) in STRIP.into_iter().zip(NAMES) {
        say(x, 273.5, if name.len() > 11 { 8.6 } else if name.len() > 9 { 9.4 } else { 10.4 }, black, name);
        for (y, caption) in [(345.0, "TUNE"), (417.5, "DECAY"), (490.0, "CTRL")] {
            say(x, y, 11.0, white, caption);
        }
    }
    for (x, y, second) in [
        (260.0, 415.5, "PTN SETTING"), (267.0, 529.5, "ERASE"), (881.0, 240.5, "EDIT"), (1026.0, 240.5, "EDIT"), (1346.0, 336.5, "TAP TEMPO"),
        (1273.0, 402.5, "EDIT"), (1346.0, 402.5, "EDIT"), (1419.0, 402.5, "EDIT"), (1382.0, 468.5, "−     NUDGE     +"),
        (1134.5, 685.5, "TRIGGER"), (1134.5, 696.0, "OUT"),
    ] {
        say(x, y, 10.0, dim, second);
    }
    for n in 0..16 {
        let x = STEP_X + STEP_GAP * n as f32;
        say(x, 782.0, 13.0, white, &(n + 1).to_string());
        match n {
            0..=10 => say(x, 893.0, 13.0, dim, front::TRACKS[n]),
            _ => say(x, 904.5, 10.0, dim, ["16th", "32nd", "1", "2", "SCATTER"][n - 11]),
        }
    }
    say(1174.0, 894.0, 10.0, dim, "ROLL");
    say(1343.0, 894.0, 10.0, dim, "FILL IN");
    say(280.0, 892.5, 10.5, black, "START/STOP");
    out
}

// ---- Lights ----------------------------------------------------------------------------------

/// The firmware's fully lit value; idle lights sit at about a twentieth to a quarter of it.
const FULL: f32 = 128.0;

/// Single lights have one colour each, which only the instrument shows: read off the photo.
fn single(led: u8) -> Color {
    match led {
        2 | 7 | 8 => c("#ff4438"),
        1 | front::PAD_LED => c("#dfe6ff"),
        _ => c("#1fdc9c"),
    }
}

/// A light's colour and how strongly to show it, 0 to 1.
fn light(frame: &Frame, led: Led) -> (Color, f32) {
    let v = |n: u8| (f32::from(frame.leds[n as usize]) / FULL).min(1.0);
    let (r, g, b) = match led {
        Led::One(n) => return (single(n), v(n).powf(0.9)),
        Led::RedGreen(r, g) => (v(r), v(g), 0.0),
        Led::Rgb(r, g, b) => (v(r), v(g), v(b)),
    };
    let top = r.max(g).max(b);
    if top == 0.0 {
        return (Color::BLACK, 0.0);
    }
    let (red, green, blue) = (c("#ff2a22"), c("#1fe07a"), c("#2f62ff"));
    let add = |f: fn(&Color) -> f32| (f(&red) * r + f(&green) * g + f(&blue) * b) / top;
    // Equal parts make white, whatever the three colours add up to.
    let white = r.min(g).min(b) / top;
    let k = [add(|c| c.r), add(|c| c.g), add(|c| c.b)].map(|x| x + (1.0 - x) * white);
    let over = k[0].max(k[1]).max(k[2]).max(1.0);
    (Color { r: k[0] / over, g: k[1] / over, b: k[2] / over, a: 1.0 }, top.powf(0.6))
}

// ---- Controls --------------------------------------------------------------------------------

/// A button that stays down for as long as the pointer or key does.
fn press(app: &App, ui: Ui, id: u8, name: &str) -> El {
    let down = app.held(id);
    let latched = app.hands.latched(id);
    let help = match keys::label(id) {
        _ if latched => format!("{name}, held down. Click to let go."),
        Some(key) => format!("{name} ({key}). Right-click to hold it down."),
        None => name.to_string(),
    };
    el().key(format!("button-{id:02x}"))
        .role("button")
        .label(name.to_string())
        .help(help)
        .focusable(true)
        .center()
        .border(if latched { 2.5 } else { 1.0 }, if latched { c(CHIP) } else if down { ui.ink } else { c("#050506") })
        .hover_brightness(1.25)
        .on_key(move |s: &mut App, event, tx| {
            let press = event.key == Key::Enter || event.key == Key::Text(" ".into());
            if press && !tx.key_repeat() {
                s.press(id);
                s.release(id);
            }
            press
        })
        .on_drag(move |s: &mut App, drag, _| match drag.phase {
            Phase::Down => s.grab(By::Pointer, id),
            Phase::Up => s.drop_by(By::Pointer),
            Phase::Move => {}
        })
        .on_secondary_press(move |s: &mut App, _, _| s.toggle_latch(id))
}

/// A dark key whose lettering lights up, as most of them do.
#[allow(clippy::too_many_arguments)]
fn key(app: &App, frame: &Frame, ui: Ui, b: Board, id: u8, at: [f32; 2], size: [f32; 2], legend: &'static str, name: &str) -> El {
    let (color, f) = front::button_led(id).map_or((ui.ink, 0.0), |l| light(frame, l));
    // Dim lights only tint the lettering; bright ones also wash over the key.
    let unlit = c("#8d9299");
    let ink = if f < 0.4 { mix(unlit, color, f / 0.4) } else { mix(color, Color::WHITE, (f - 0.4) * 0.6) };
    let wash = (f - 0.3).max(0.0) * 0.24;
    let (top, bottom) = if app.held(id) { ("#151618", "#1d1f22") } else { ("#303338", "#1c1e21") };
    let round = size[0] == size[1];
    let longest = legend.split('\n').map(str::len).max().unwrap_or(0);
    let text = if size[0] < 30.0 { 14.0 } else if longest > 5 && size[0] < 50.0 { 9.8 } else { 11.0 };
    b.put(at[0], at[1], size[0], size[1], press(app, ui, id, name))
        .radius(if round { size[0] / 2.0 } else { 3.5 } * b.s)
        .gradient(mix(c(top), color, wash), mix(c(bottom), color, wash))
        .child(col().items_center().children(legend.split('\n').map(|l| t(l, b.style(text, 700.0), ink))).a11y_hidden())
}

/// A translucent key that lights as a whole.
fn lamp(app: &App, frame: &Frame, ui: Ui, b: Board, id: u8, at: [f32; 2], size: [f32; 2], name: &str) -> El {
    let (color, f) = front::button_led(id).map_or((ui.ink, 0.0), |l| light(frame, l));
    let down = app.held(id);
    let face = canvas_with(move |[w, h], _| {
        let body = mix(c("#43474d"), color, f);
        let edge = mix(c("#24272b"), color, f * 0.62);
        let i = 4.0 * b.s;
        let glow = mix(body, Color::WHITE, 0.08 + 0.3 * f);
        Shape::new()
            .rounded_rect_gradient([0.0, 0.0, w, h], 4.0 * b.s, ShapeGradient::vertical(mix(c("#6a6e75"), color, f * 0.5), mix(c("#1c1e21"), color, f * 0.4)))
            .rounded_rect(
                [1.5 * b.s, 1.5 * b.s, w - 3.0 * b.s, h - 3.0 * b.s],
                3.0 * b.s,
                mix(c("#17181a"), color, f * 0.35),
            )
            .rounded_rect_gradient(
                [i, i, w - 2.0 * i, h - 2.0 * i],
                2.5 * b.s,
                ShapeGradient::radial([w / 2.0, h * 0.5], w.max(h) * 0.62, [(0.0, if down { body } else { glow }), (0.55, body), (1.0, edge)]),
            )
            .rounded_rect([i + b.s, i + b.s, w - 2.0 * i - 2.0 * b.s, 1.2 * b.s], 0.6 * b.s, Color::WHITE.alpha(if down { 0.05 } else { 0.25 }))
    });
    b.put(at[0], at[1], size[0], size[1], press(app, ui, id, name)).radius(4.0 * b.s).child(
        face.absolute(0.0, 0.0).size(size[0] * b.s, size[1] * b.s).a11y_hidden(),
    )
}

/// How far a knob turns either side of straight up.
const TURN: f32 = 2.62;

/// A ribbed black cap seen from above. `angle` runs clockwise from straight up.
fn cap(size: f32, angle: f32, pointer: bool, stops: bool) -> El {
    // Room around the cap for its shadow and the printed end marks.
    let room = size * 0.36;
    canvas_with(move |[w, h], _| {
        let (x, y, r) = (w / 2.0, h / 2.0, size / 2.0);
        let ring = |r: f32, dy: f32| [x - r, y - r + dy, 2.0 * r, 2.0 * r];
        let at = |a: f32, k: f32| [x + a.sin() * r * k, y - a.cos() * r * k];
        let mut s = Shape::new();
        if stops {
            for a in [-TURN, TURN] {
                let [dx, dy] = at(a, 1.3);
                let dot = (r * 0.065).max(1.0);
                s = s.rounded_rect([dx - dot, dy - dot, 2.0 * dot, 2.0 * dot], dot, c(PRINT));
            }
        }
        for (grow, alpha) in [(1.13, 0.16), (1.08, 0.24), (1.03, 0.4)] {
            s = s.rounded_rect(ring(r * grow, r * 0.10), r * grow, Color::BLACK.alpha(alpha));
        }
        // The skirt, its ribs, then the top, each lit from above.
        s = s.rounded_rect_gradient(ring(r, 0.0), r, ShapeGradient::vertical(c("#55595f"), c("#0b0c0d")));
        s = s.rounded_rect_gradient(ring(r - 0.8, 0.0), r, ShapeGradient::vertical(c("#303338"), c("#121315")));
        let ribs = 30;
        for n in 0..ribs {
            let a = angle + (n as f32 + 0.5) * TAU / ribs as f32;
            s = s.line(at(a, 0.83), at(a, 0.985), r * 0.075, LineCap::Butt, Color::BLACK.alpha(0.62));
        }
        s = s
            .rounded_rect(ring(r * 0.835, r * 0.03), r, Color::BLACK.alpha(0.55))
            .rounded_rect_gradient(ring(r * 0.81, 0.0), r, ShapeGradient::vertical(c("#5a5e65"), c("#1a1b1e")))
            .rounded_rect_gradient(ring(r * 0.81 - 1.0, 0.0), r, ShapeGradient::vertical(c("#3a3d43"), c("#222427")));
        if pointer {
            s = s.line(at(angle, 0.42), at(angle, 0.96), (r * 0.125).max(1.8), LineCap::Butt, Color::WHITE);
        }
        s
    })
    .absolute(-room, -room)
    .size(size + 2.0 * room, size + 2.0 * room)
    .a11y_hidden()
}

/// How far a wheel turned. With ⇧ held macOS takes a mouse's wheel for a sideways one.
fn along(event: WheelEvent) -> f32 {
    if event.dy == 0.0 { event.dx } else { event.dy }
}

fn step_for(event: &KeyEvent) -> Option<i32> {
    // With ⌥ the arrows go to another knob instead.
    if event.mods.alt {
        return None;
    }
    Some(match event.key {
        Key::Up | Key::Right => 1,
        Key::Down | Key::Left => -1,
        Key::PageUp => 16,
        Key::PageDown => -16,
        Key::Home => -255,
        Key::End => 255,
        _ => return None,
    })
}

/// A knob with end stops, 0 to 255 as the panel reports it.
fn knob(app: &App, b: Board, id: u8, at: [f32; 2], size: f32, name: String) -> El {
    let value = app.values[id as usize];
    let f = f32::from(value) / 255.0;
    b.put(at[0], at[1], size, size, el())
        .key(format!("knob-{id:02x}"))
        .role("slider")
        .label(name.clone())
        .help(name)
        .range_value(value.into(), 0.0, 255.0)
        .focusable(true)
        .radius(size * b.s / 2.0)
        .focus_ring(2.5, 1.5, c(CHIP))
        .on_drag(move |s: &mut App, drag, _| match drag.phase {
            Phase::Down if drag.clicks == 2 => s.set_value(id, 128),
            Phase::Down => drag.data = s.values[id as usize].into(),
            Phase::Move if drag.clicks < 2 => s.set_value(id, (drag.data + (drag.dx - drag.dy) * 1.5) as i32),
            _ => {}
        })
        .on_wheel(move |s: &mut App, event, _| {
            let by = s.wheel(along(event), 1.0);
            s.set_value(id, i32::from(s.values[id as usize]) + by);
            true
        })
        .on_key(move |s: &mut App, event, _| {
            let Some(by) = step_for(event) else { return false };
            s.set_value(id, i32::from(s.values[id as usize]) + by);
            true
        })
        .child(cap(size * b.s, (2.0 * f - 1.0) * TURN, true, true))
}

/// An endless dial: VALUE or TEMPO.
fn dial(app: &App, b: Board, which: usize, at: [f32; 2], size: f32, name: &'static str) -> El {
    b.put(at[0], at[1], size, size, el())
        .key(format!("dial-{which}"))
        .role("slider")
        .label(name)
        .help(name)
        .focusable(true)
        .radius(size * b.s / 2.0)
        .focus_ring(2.5, 1.5, c(CHIP))
        .on_drag(move |s: &mut App, drag, _| match drag.phase {
            Phase::Down => drag.data = 0.0,
            Phase::Move => {
                let steps = ((drag.dx - drag.dy) / 8.0).trunc();
                s.turn(which, (steps - drag.data) as i32);
                drag.data = steps;
            }
            Phase::Up => {}
        })
        .on_wheel(move |s: &mut App, event, _| {
            let by = s.wheel(along(event), 0.1);
            s.turn(which, by);
            true
        })
        .on_key(move |s: &mut App, event, _| {
            let Some(by) = step_for(event) else { return false };
            s.turn(which, by.clamp(-10, 10));
            true
        })
        // Less than a rib a step, so the ribs are seen to turn the right way.
        .child(cap(size * b.s, app.dials[which] as f32 * TAU / 100.0, false, false))
}

// ---- Left of the tracks ----------------------------------------------------------------------

type Place = (u8, [f32; 2], [f32; 2], &'static str, &'static str);
const START_AT: [f32; 2] = [279.0, 836.0];
const START_SIZE: [f32; 2] = [80.0, 52.0];
const PAD_AT: [f32; 2] = [1418.0, 692.0];
const PAD_SIZE: [f32; 2] = [68.0, 66.0];
const VARIATION_SIZE: [f32; 2] = [26.0, 41.0];
const STEP_SIZE: [f32; 2] = [54.0, 80.0];

fn variation_at(n: usize) -> [f32; 2] {
    [239.0 + 42.7 * (n % 4) as f32, if n < 4 { 652.0 } else { 711.0 }]
}

fn step_at(n: u8) -> [f32; 2] {
    [STEP_X + STEP_GAP * f32::from(n), 837.0]
}

const LEFT: [Place; 10] = [
    (front::SHIFT, [267.0, 312.0], [42.0, 42.0], "SHIFT", "SHIFT"),
    (front::CLEAR, [340.0, 312.0], [42.0, 42.0], "CLEAR", "CLEAR"),
    (front::PTN_SELECT, [260.0, 384.0], [60.0, 37.0], "PTN\nSELECT", "PTN SELECT"),
    (front::TR_REC, [347.0, 384.0], [60.0, 37.0], "TR-REC", "TR-REC"),
    (front::LAST, [267.0, 450.0], [44.0, 28.0], "LAST", "LAST"),
    (front::SUB, [340.0, 450.0], [44.0, 28.0], "SUB", "SUB"),
    (front::MOTION_ON, [267.0, 503.5], [44.0, 28.0], "ON", "MOTION ON"),
    (front::MOTION_REC, [340.0, 503.5], [44.0, 28.0], "REC", "MOTION REC"),
    (front::INST_PLAY, [260.0, 569.0], [60.0, 37.0], "INST\nPLAY", "INST PLAY"),
    (front::INST_REC, [347.0, 569.0], [60.0, 37.0], "INST\nREC", "INST REC"),
];

fn left(app: &App, frame: &Frame, ui: Ui, b: Board) -> Vec<El> {
    use front::*;
    let mut out = vec![
        knob(app, b, K_VOLUME, [268.0, 212.0], 46.0, "Volume".into()),
        knob(app, b, K_EXT_IN, [341.0, 212.0], 46.0, "External in level".into()),
    ];
    for (id, at, size, legend, name) in LEFT {
        out.push(key(app, frame, ui, b, id, at, size, legend, name));
    }
    const NAMES: [&str; 8] = ["A", "B", "C", "D", "E", "F", "G", "H"];
    for (n, name) in NAMES.into_iter().enumerate() {
        let at = variation_at(n);
        out.push(key(app, frame, ui, b, VARIATION + n as u8, at, VARIATION_SIZE, name, &format!("Variation {name}")));
    }
    out.push(lamp(app, frame, ui, b, START, START_AT, START_SIZE, "START / STOP"));
    out
}

// ---- Above the tracks ------------------------------------------------------------------------

/// Bars between automatic fills, and where the switch points for each.
const FILLS: [(&str, f32); 6] = [("32", -1.15), ("16", -0.62), ("12", 0.0), ("8", 0.62), ("4", 1.12), ("2", 1.68)];

const TOP: [Place; 4] = [
    (front::ACCENT, [STRIP[1], 212.5], [44.0, 28.0], "STEP", "ACCENT STEP"),
    (front::MASTER_FX, [STRIP[6], 212.5], [44.0, 28.0], "ON", "MASTER FX ON"),
    (front::AUTO_FILL, [STRIP[8], 212.5], [44.0, 28.0], "ON", "AUTO FILL IN ON"),
    (front::MANUAL_TRIG, [STRIP[10], 212.5], [44.0, 28.0], "MANUAL\nTRIG", "MANUAL TRIG"),
];

fn effects(app: &App, frame: &Frame, ui: Ui, b: Board) -> Vec<El> {
    use front::*;
    let mut out: Vec<El> = [
        (K_ACCENT, 0, "Accent level"),
        (K_REVERB, 2, "Reverb level"),
        (K_DELAY_LEVEL, 3, "Delay level"),
        (K_DELAY_TIME, 4, "Delay time"),
        (K_DELAY_FEEDBACK, 5, "Delay feedback"),
        (K_MASTER_FX, 7, "Master FX control"),
    ]
    .map(|(id, n, name)| knob(app, b, id, [STRIP[n], 212.0], 46.0, name.into()))
    .into();
    for (id, at, size, legend, name) in TOP {
        out.push(key(app, frame, ui, b, id, at, size, legend, name));
    }
    let fill = app.values[K_FILL_IN as usize].min(5);
    let (x, y) = (STRIP[9], 214.0);
    out.push(
        b.put(x, y, 42.0, 42.0, el())
            .key("fill-in")
            .role("slider")
            .label("Auto fill in every")
            .help(format!("Auto fill in every {} bars", FILLS[fill as usize].0))
            .range_value(fill.into(), 0.0, 5.0)
            .focusable(true)
            .radius(21.0 * b.s)
            .focus_ring(2.5, 1.5, c(CHIP))
            .on_drag(|s: &mut App, drag, _| match drag.phase {
                Phase::Down => drag.data = s.values[K_FILL_IN as usize].into(),
                Phase::Move => s.set_value(K_FILL_IN, ((drag.data + (drag.dx - drag.dy) / 18.0).round() as i32).min(5)),
                Phase::Up => {}
            })
            .on_wheel(|s: &mut App, event, _| {
                let by = s.wheel(along(event), 0.05);
                s.set_value(K_FILL_IN, (i32::from(s.values[K_FILL_IN as usize]) + by).min(5));
                true
            })
            .on_key(|s: &mut App, event, _| {
                let Some(by) = step_for(event) else { return false };
                s.set_value(K_FILL_IN, (i32::from(s.values[K_FILL_IN as usize]) + by).min(5));
                true
            })
            .child(cap(42.0 * b.s, FILLS[fill as usize].1, true, false)),
    );
    // The numbers around the switch can be clicked too.
    for (n, (bars, angle)) in FILLS.into_iter().enumerate() {
        let at = [x + angle.sin() * 33.0 * b.s / b.x, y - angle.cos() * 32.0 * b.s / b.y];
        let on = n == fill as usize;
        out.push(
            b.put(at[0], at[1], 16.0, 13.0, el())
                .key(format!("fill-{n}"))
                .center()
                .on_press(move |s: &mut App| s.set_value(K_FILL_IN, n as i32))
                .child(t(bars, b.style(10.5, if on { 800.0 } else { 600.0 }), c(if on { PRINT } else { PRINT_DIM })))
                .a11y_hidden(),
        );
    }
    out
}

// ---- Tracks ----------------------------------------------------------------------------------

/// The level fader, its slot outlined by the track's two coloured lights.
fn fader(app: &App, frame: &Frame, b: Board, track: usize) -> El {
    let id = front::LANES[track][0];
    let name = format!("{} level", front::TRACKS[track]);
    let value = app.values[id as usize];
    let f = f32::from(value) / 255.0;
    let [upper, lower] = front::fader_leds(track).map(|l| light(frame, l));
    let height = FADER_HEIGHT * b.y;
    let cap = CAP[1] * b.s;
    let travel = height - cap;
    let [x, top] = b.at(STRIP[track], FADER_TOP);
    let width = 54.0 * b.s;
    canvas_with(move |[w, h], _| {
        let (x, u) = (w / 2.0, b.s);
        let y = (1.0 - f) * (h - cap);
        let (y0, y1) = (6.0 * u, h - 8.0 * u);
        let off = c("#2c2f33");
        let shade = |alpha: Option<f32>| {
            let tone = |(color, k): (Color, f32)| match alpha {
                Some(a) => color.alpha(a * k),
                None => mix(off, mix(color, Color::WHITE, 0.12 * k), k),
            };
            ShapeGradient::vertical(tone(upper), tone(lower))
        };
        let slot = |s: Shape, half: f32, g: ShapeGradient| {
            s.rounded_rect_gradient([x - half * u, y0 + (11.0 - half) * u, 2.0 * half * u, y1 - y0 - 2.0 * (11.0 - half) * u], (half * 0.42).max(2.0) * u, g)
        };
        let mut s = Shape::new();
        for (half, alpha) in [(19.0, 0.06), (17.0, 0.08), (15.0, 0.12), (13.0, 0.2)] {
            s = slot(s, half, shade(Some(alpha)));
        }
        s = slot(s, 11.0, shade(None));
        s = slot(s, 7.6, ShapeGradient::vertical(c("#0a0a0b"), c("#060607")));
        s = s.rounded_rect([x - 1.6 * u, y0 + 8.0 * u, 3.2 * u, y1 - y0 - 16.0 * u], 1.6 * u, Color::BLACK);
        // The cap: a bevelled bar with a white line across its ridge.
        let (l, cw) = (x - CAP[0] / 2.0 * u, CAP[0] * u);
        for (grow, alpha) in [(3.0, 0.2), (1.5, 0.35)] {
            s = s.rounded_rect([l - grow * u, y - grow * u + 3.0 * u, cw + 2.0 * grow * u, cap + 2.0 * grow * u], 4.0 * u, Color::BLACK.alpha(alpha));
        }
        s.rounded_rect_gradient([l, y, cw, cap], 2.5 * u, ShapeGradient::vertical(c("#50545a"), c("#0f1011")))
            .rounded_rect_gradient([l + u, y + u, cw - 2.0 * u, cap * 0.44], 1.5 * u, ShapeGradient::vertical(c("#2a2c30"), c("#5c6067")))
            .rect_gradient([l + u, y + cap * 0.56, cw - 2.0 * u, cap * 0.40], ShapeGradient::vertical(c("#3a3d42"), c("#1a1b1d")))
            .rect([l + u, y + cap * 0.46, cw - 2.0 * u, (cap * 0.10).max(2.0)], c("#f4f6f8"))
    })
    .key(format!("fader-{track}"))
    .role("slider")
    .label(name.clone())
    .help(name)
    .range_value(value.into(), 0.0, 255.0)
    .focusable(true)
    .radius(4.0)
    .focus_ring(2.5, 1.5, c(CHIP))
    .absolute(x - width / 2.0, top)
    .size(width, height)
    .on_drag(move |s: &mut App, drag, _| {
        let at = (1.0 - f32::from(s.values[id as usize]) / 255.0) * travel;
        match drag.phase {
            // Take hold of the cap where it was grabbed, or bring it to a press beside it.
            Phase::Down => drag.data = if (at..at + cap).contains(&drag.y) { drag.y - at } else { cap / 2.0 },
            Phase::Up => return,
            Phase::Move => {}
        }
        s.set_value(id, ((1.0 - (drag.y - drag.data) / travel) * 255.0).round() as i32);
    })
    .on_wheel(move |s: &mut App, event, _| {
        let by = s.wheel(along(event), 1.0);
        s.set_value(id, i32::from(s.values[id as usize]) + by);
        true
    })
    .on_key(move |s: &mut App, event, _| {
        let Some(by) = step_for(event) else { return false };
        s.set_value(id, i32::from(s.values[id as usize]) + by);
        true
    })
}

fn tracks(app: &App, frame: &Frame, ui: Ui, b: Board) -> Vec<El> {
    let mut out = Vec::new();
    for (n, x) in STRIP.into_iter().enumerate() {
        let track = front::TRACKS[n];
        // LANES holds level, ctrl, decay, tune; the panel has tune at the top.
        for (lane, y, name) in [(3, 311.0, "tune"), (2, 383.5, "decay"), (1, 456.0, "ctrl")] {
            out.push(knob(app, b, front::LANES[n][lane], [x, y], 46.0, format!("{track} {name}")));
        }
        out.push(fader(app, frame, b, n));
        out.push(key(app, frame, ui, b, front::TRACK + n as u8, [x, 718.5], [44.0, 28.0], track, track));
    }
    out
}

// ---- Right of the tracks ---------------------------------------------------------------------

/// The light around the tempo dial, from its four LEDs.
fn tempo_ring(frame: &Frame, b: Board) -> El {
    let v = front::TEMPO_LEDS.map(|n| light(frame, Led::One(n)));
    canvas_with(move |[w, h], _| {
        let (x, y) = (w / 2.0, h / 2.0);
        let color = v[0].0;
        let parts = 72;
        let mut s = Shape::new();
        // The glow is even all the way round; the ring itself shows each light.
        let glow = v.iter().map(|l| l.1).sum::<f32>() / 4.0;
        for (r, alpha) in [(53.0, 0.05), (51.0, 0.07), (49.0, 0.12), (47.0, 0.2)] {
            s = s.rounded_rect([x - r * b.s, y - r * b.s, 2.0 * r * b.s, 2.0 * r * b.s], r * b.s, color.alpha(alpha * glow));
        }
            for n in 0..parts {
                let a = n as f32 * TAU / parts as f32;
                let (right, up) = ((a.sin() + 1.0) / 2.0, (a.cos() + 1.0) / 2.0);
                // Lower left, lower right, upper left, upper right.
                let k = (v[0].1 * (1.0 - right) + v[1].1 * right) * (1.0 - up) + (v[2].1 * (1.0 - right) + v[3].1 * right) * up;
                // Each part runs a little under the next, so no seams show.
                let (from, to) = (a - FRAC_PI_2, a - FRAC_PI_2 + TAU / parts as f32 + 0.02);
                let tone = mix(c("#24272a"), mix(color, Color::WHITE, 0.2 * k), k);
                s = s.stroke_path(&Path::arc([x, y], 43.0 * b.s, from, to), 5.0 * b.s, LineCap::Butt, tone);
            }
        s
    })
    .a11y_hidden()
}

const RIGHT: [Place; 9] = [
    (front::WRITE, [1273.0, 309.0], [46.0, 28.0], "WRITE", "WRITE"),
    (front::ENTER, [1346.0, 309.0], [46.0, 28.0], "ENTER", "ENTER"),
    (front::KIT, [1273.0, 376.0], [46.0, 28.0], "KIT", "KIT"),
    (front::INST, [1346.0, 376.0], [46.0, 28.0], "INST", "INST"),
    (front::SAMPLE, [1419.0, 376.0], [46.0, 28.0], "SAMPLE", "SAMPLE"),
    (front::CTRL_SELECT, [1273.0, 441.5], [46.0, 28.0], "CTRL\nSELECT", "CTRL SELECT"),
    (front::COPY, [1346.0, 441.5], [46.0, 28.0], "COPY", "COPY"),
    (front::UTILITY, [1419.0, 441.5], [46.0, 28.0], "UTILITY", "UTILITY"),
    (front::MUTE, [1285.0, 718.5], [66.0, 28.0], "MUTE", "MUTE"),
];

fn right(app: &App, frame: &Frame, ui: Ui, b: Board) -> Vec<El> {
    use front::*;
    let mut out = vec![
        b.put(1346.0, 214.0, 202.0, 54.0, el()).child(lcd::lcd(frame, ui, 202.0 * b.s, 54.0 * b.s)),
        dial(app, b, 0, [1419.0, 308.0], DIALS[0], "Value"),
        b.put(1310.0, 505.0, 100.0, 42.0, el()).child(lcd::tempo(frame, ui, 100.0 * b.s, 42.0 * b.s)),
        b.put(1310.0, 603.0, 110.0, 110.0, tempo_ring(frame, b)),
        dial(app, b, 1, [1310.0, 603.0], DIALS[1], "Tempo"),
        knob(app, b, K_SHUFFLE, [1419.0, 549.0], SHUFFLE, "Shuffle".into()),
    ];
    for (id, at, size, legend, name) in RIGHT {
        out.push(key(app, frame, ui, b, id, at, size, legend, name));
    }
    let (color, k) = light(frame, Led::One(PAD_LED));
    let (top, bottom) = if app.pad_down { ("#8f9399", "#a3a7ad") } else { ("#c9ccd1", "#a5a9af") };
    out.push(
        b.put(PAD_AT[0], PAD_AT[1], PAD_SIZE[0], PAD_SIZE[1], el())
            .key("pad")
            .role("button")
            .label("Trigger pad")
            .help("Trigger pad: press lower for a harder hit")
            .radius(4.0 * b.s)
            .gradient(mix(c(top), Color::WHITE, k), mix(c(bottom), color, k))
            .border(1.0, c("#050506"))
            .on_drag(move |s: &mut App, drag, _| match drag.phase {
                Phase::Down => s.pad((40.0 + 215.0 * (drag.y / drag.h).clamp(0.0, 1.0)) as u8),
                Phase::Up => s.pad(0),
                Phase::Move => {}
            }),
    );
    out
}

// ---- Steps -----------------------------------------------------------------------------------

fn steps(app: &App, frame: &Frame, ui: Ui, b: Board) -> Vec<El> {
    (0..16)
        .map(|n| lamp(app, frame, ui, b, front::STEP + n, step_at(n), STEP_SIZE, &format!("Step {}", n + 1)))
        .collect()
}

impl App {
    pub fn send(&self, command: Command) {
        if let Some(run) = &self.run {
            run.engine.send(command);
        }
    }

    pub fn set_value(&mut self, id: u8, value: i32) {
        let value = value.clamp(0, 255) as u8;
        if self.values[id as usize] != value {
            self.values[id as usize] = value;
            self.moves.note(Part::Value(id));
            self.send(Command::Value(id, value));
        }
    }

    pub fn turn(&mut self, which: usize, by: i32) {
        if by != 0 {
            self.dials[which] += by;
            self.moves.note(Part::Dial(which));
            self.send(Command::Encoder(which, by.clamp(-63, 63) as i8));
        }
    }

    pub fn pad(&mut self, force: u8) {
        self.pad_down = force > 0;
        self.send(Command::Pad(force));
    }

    /// Whole steps from a scroll, keeping what is left over for the next one.
    pub fn wheel(&mut self, points: f32, per_point: f32) -> i32 {
        // Moving the fingers up turns the control up, as native sliders do.
        self.scrolled -= points * per_point;
        let steps = self.scrolled.trunc();
        self.scrolled -= steps;
        steps as i32
    }
}
