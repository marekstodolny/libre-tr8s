//! What holds each button down: a key, the pointer, or a latch, which stands in for a second hand.
use crate::App;
use crate::engine::Command;
use crate::keys::HostKey;
use crate::moves::Part;
use tr8s_emu::front;

/// Not a button of the panel's matrix: the trigger pad, when a key hits it.
pub const PAD: u8 = 0xff;
/// How hard a key hits the pad.
const PAD_FORCE: u8 = 160;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum By {
    Key(HostKey),
    /// The Mac's Shift key, which reports itself apart from the others.
    Shift,
    Pointer,
    /// The app itself, for a tap.
    Menu,
    /// An agent, by its number. It isn't at the keyboard, so nothing but itself lets go for it.
    Agent(u32),
    /// Stays down until let go on purpose.
    Latch,
}

impl By {
    /// Whether it holds on when the window loses the keyboard.
    fn stays(self) -> bool {
        matches!(self, By::Latch | By::Agent(_))
    }
}

#[derive(Debug, Default)]
pub struct Hands {
    holds: Vec<(By, u8)>,
    /// Whether the next button pressed stays down.
    pub armed: bool,
    shift: bool,
}

impl Hands {
    pub fn held(&self, id: u8) -> bool {
        self.holds.iter().any(|h| h.1 == id)
    }

    pub fn latched(&self, id: u8) -> bool {
        self.holds.contains(&(By::Latch, id))
    }

    /// Every button that is down, each once, in the order they went down.
    pub fn down(&self) -> Vec<u8> {
        let mut ids = vec![];
        for (_, id) in &self.holds {
            if !ids.contains(id) {
                ids.push(*id);
            }
        }
        ids
    }

    pub fn latches(&self) -> Vec<u8> {
        self.holds.iter().filter(|h| h.0 == By::Latch).map(|h| h.1).collect()
    }

    /// Whether anything is down that would stick if its release never came.
    pub fn fleeting(&self) -> bool {
        self.holds.iter().any(|h| !h.0.stays())
    }

    /// For a machine that has only just started: nothing is down but the latches and what agents hold.
    pub fn keep_latches(&mut self) {
        self.holds.retain(|h| h.0.stays());
        self.shift = false;
    }
}

impl App {
    /// Changes what holds what, and tells the machine about the buttons that moved.
    fn change(&mut self, how: impl FnOnce(&mut Vec<(By, u8)>)) {
        let before = self.hands.down();
        how(&mut self.hands.holds);
        let after = self.hands.down();
        for &id in before.iter().filter(|id| !after.contains(id)) {
            self.move_button(id, false);
        }
        for &id in after.iter().filter(|id| !before.contains(id)) {
            self.move_button(id, true);
        }
    }

    fn move_button(&mut self, id: u8, down: bool) {
        self.moves.note(Part::Button(id));
        match id {
            PAD => self.pad(if down { PAD_FORCE } else { 0 }),
            _ => self.send(Command::Button(id, down)),
        }
    }

    /// Presses a button. If it is latched that lets go of it instead, and if the next one is to stay
    /// down, it does.
    pub fn grab(&mut self, by: By, id: u8) {
        if self.hands.latched(id) {
            // Shift is also half of many Mac shortcuts, so that key leaves the latch alone.
            if by != By::Shift {
                self.change(|h| h.retain(|h| h.1 != id));
            }
        } else if self.hands.armed && id != PAD {
            self.hands.armed = false;
            self.latch(id);
        } else if !self.hands.holds.contains(&(by, id)) {
            self.change(|h| h.push((by, id)));
        }
    }

    pub fn drop_by(&mut self, by: By) {
        self.change(|h| h.retain(|h| h.0 != by));
    }

    pub fn latch(&mut self, id: u8) {
        self.change(|h| h.push((By::Latch, id)));
    }

    pub fn toggle_latch(&mut self, id: u8) {
        self.hands.armed = false;
        if self.hands.latched(id) {
            self.change(|h| h.retain(|h| h.1 != id));
        } else {
            self.latch(id);
        }
    }

    pub fn drop_latches(&mut self) {
        self.hands.armed = false;
        self.drop_by(By::Latch);
    }

    /// Lets go of whatever a key or the pointer holds.
    pub fn let_go(&mut self) {
        self.hands.shift = false;
        self.change(|h| h.retain(|h| h.0.stays()));
        if self.pad_down && !self.held(PAD) {
            self.pad(0);
        }
    }

    /// The Mac's modifier keys. ⌘ starts a shortcut, and a key's release may get lost in one.
    pub fn modifiers_are(&mut self, shift: bool, cmd: bool) {
        if cmd {
            self.change(|h| h.retain(|h| !matches!(h.0, By::Key(_) | By::Shift)));
        }
        let shift = shift && !cmd;
        if shift != self.hands.shift {
            self.hands.shift = shift;
            if shift { self.grab(By::Shift, front::SHIFT) } else { self.drop_by(By::Shift) }
        }
    }

    pub fn held(&self, id: u8) -> bool {
        self.hands.held(id)
    }

    /// Presses a button whatever the toolbar's lock is set to, which is meant for the user.
    pub fn hold_by(&mut self, by: By, id: u8) {
        self.change(|h| h.push((by, id)));
    }

    /// Hits the pad as hard as this, until `release_by`.
    pub fn hit_pad(&mut self, by: By, force: u8) {
        self.hands.holds.push((by, PAD));
        self.moves.note(Part::Button(PAD));
        self.pad(force);
    }

    pub fn release_by(&mut self, by: By, id: u8) {
        self.change(|h| h.retain(|h| *h != (by, id)));
    }

    pub fn drop_agents(&mut self) {
        self.change(|h| h.retain(|h| !matches!(h.0, By::Agent(_))));
    }

    pub fn press(&mut self, id: u8) {
        self.grab(By::Menu, id);
    }

    pub fn release(&mut self, id: u8) {
        self.release_by(By::Menu, id);
    }
}
