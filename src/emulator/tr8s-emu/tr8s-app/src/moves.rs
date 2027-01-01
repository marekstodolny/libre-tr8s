//! Lights up each control as it is worked, for whoever is watching: a ring like the one Tab shows, in a colour
//! for each kind of control. It doesn't matter who works them: the user, an agent or a menu.
use crate::panel::{self, Board};
use crate::{App, front};
use rune::{Color, El, el, hex};
use std::time::{Duration, Instant};

/// How long a control stays lit after its last move, so that a short tap can be seen, and how much of that it
/// spends going out.
const STAY: Duration = Duration::from_millis(450);
const FADE: Duration = Duration::from_millis(300);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Part {
    Button(u8),
    /// A knob, a fader or the AUTO FILL IN switch, by its number in `front`.
    Value(u8),
    /// VALUE or TEMPO.
    Dial(usize),
}

impl Part {
    fn color(self) -> Color {
        hex(match self {
            Part::Button(_) => "#ffb428",
            Part::Value(id) if is_fader(id) => "#ff4fc3",
            Part::Value(_) => "#3cd6ff",
            Part::Dial(_) => "#7be86a",
        })
        .expect("colour literal")
    }
}

fn is_fader(id: u8) -> bool {
    front::LANES.iter().any(|lanes| lanes[0] == id)
}

#[derive(Default)]
pub struct Moves {
    pub shown: bool,
    /// What moved lately, and when it last did.
    lately: Vec<(Part, Instant)>,
}

impl Moves {
    pub fn note(&mut self, part: Part) {
        if self.shown {
            self.lately.retain(|m| m.0 != part);
            self.lately.push((part, Instant::now()));
        }
    }

    pub fn show(&mut self, on: bool) {
        self.shown = on;
        self.lately.clear();
    }

    /// Forgets what has gone out. Says whether anything has to be drawn again.
    pub fn pass(&mut self) -> bool {
        let any = !self.lately.is_empty();
        self.lately.retain(|m| m.1.elapsed() < STAY);
        any
    }

    pub fn fading(&self) -> bool {
        !self.lately.is_empty()
    }
}

/// How brightly a control is lit this long after its last move.
fn strength(since: Duration) -> f32 {
    (STAY.saturating_sub(since).as_secs_f32() / FADE.as_secs_f32()).min(1.0)
}

/// What is lit now, and how brightly. A button is for as long as it is down.
fn lit(app: &App) -> Vec<(Part, f32)> {
    if !app.moves.shown {
        return vec![];
    }
    let mut all: Vec<_> = app.hands.down().into_iter().map(|id| (Part::Button(id), 1.0)).collect();
    for &(part, at) in &app.moves.lately {
        if !all.iter().any(|l| l.0 == part) {
            all.push((part, strength(at.elapsed())));
        }
    }
    all.retain(|l| l.1 > 0.0);
    all
}

/// The rings, to go over the panel. They take no clicks.
pub fn rings(app: &App, b: Board) -> Vec<El> {
    let mut out = vec![];
    for (part, strength) in lit(app) {
        let Some(([x, y, w, h], radius)) = panel::outline(app, b, part) else { continue };
        let color = part.color();
        // The ring, and a glow around it.
        for (gap, width, alpha) in [(9.0, 7.0, 0.10), (6.0, 4.5, 0.20), (2.0, 3.0, 1.0)] {
            let grow = (gap + width) * b.scale();
            out.push(
                el().absolute(x - grow, y - grow)
                    .size(w + 2.0 * grow, h + 2.0 * grow)
                    .radius(radius + grow)
                    .border(width * b.scale(), color.alpha(alpha * strength))
                    .inert()
                    .a11y_hidden(),
            );
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::hands::By;

    fn parts(app: &App) -> Vec<Part> {
        lit(app).into_iter().map(|l| l.0).collect()
    }

    #[test]
    fn what_moves_is_lit_and_goes_out() {
        let mut app = App::new();
        app.set_value(front::K_REVERB, 40);
        app.moves.show(true);
        assert!(parts(&app).is_empty(), "what moved before isn't shown");
        app.set_value(front::K_REVERB, 50);
        app.set_value(front::K_REVERB, 50);
        app.set_value(front::K_REVERB, 60);
        app.turn(1, 3);
        app.press(front::MUTE);
        app.release(front::MUTE);
        app.hold_by(By::Agent(1), front::SHIFT);
        assert_eq!(parts(&app), [Part::Button(front::SHIFT), Part::Value(front::K_REVERB), Part::Dial(1), Part::Button(front::MUTE)]);
        app.moves.lately.iter_mut().for_each(|m| m.1 -= STAY);
        assert!(app.moves.pass() && !app.moves.fading());
        assert_eq!(parts(&app), [Part::Button(front::SHIFT)], "still down");
        app.moves.show(false);
        app.turn(0, 1);
        assert!(parts(&app).is_empty());
    }

    #[test]
    fn a_ring_holds_then_fades() {
        assert_eq!(strength(Duration::ZERO), 1.0);
        assert_eq!(strength(STAY - FADE), 1.0);
        assert!((strength(STAY - FADE / 2) - 0.5).abs() < 0.01);
        assert_eq!(strength(STAY * 2), 0.0);
    }

    #[test]
    fn every_control_has_a_place_and_faders_follow_their_cap() {
        let mut app = App::new();
        let b = Board::new(1272.0, 762.0);
        let at = |app: &App, part| panel::outline(app, b, part).unwrap_or_else(|| panic!("no place for {part:?}")).0;
        for id in (0..0x39).chain([front::SHIFT, front::CLEAR, crate::hands::PAD]) {
            at(&app, Part::Button(id));
        }
        for id in front::LANES.into_iter().flatten() {
            at(&app, Part::Value(id));
        }
        use front::*;
        for id in [K_ACCENT, K_EXT_IN, K_VOLUME, K_DELAY_LEVEL, K_DELAY_FEEDBACK, K_REVERB, K_DELAY_TIME, K_MASTER_FX, K_SHUFFLE, K_FILL_IN] {
            at(&app, Part::Value(id));
        }
        at(&app, Part::Dial(0));
        at(&app, Part::Dial(1));
        let fader = LANES[2][0];
        app.set_value(fader, 0);
        let low = at(&app, Part::Value(fader))[1];
        app.set_value(fader, 255);
        assert!(at(&app, Part::Value(fader))[1] < low - 100.0);
    }
}
