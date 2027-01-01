//! The Settings window: what the app remembers for the next start. Each choice is a file in the app's folder
//! that is there while the choice isn't the usual one.

use crate::theme::*;
use crate::{App, agents, files, usb_device};
use rune::{Color, ColorScheme, Cx, El, Key, KeyEvent, SharedWindowSpec, Titlebar, Tx, WindowOptions, col, el, row};

pub const LABELS_OFF: &str = "key labels off";
pub const MOVES: &str = "show moves";
pub const USB_SOUND: &str = "sound to USB";
pub const ALSO: &str = "sound here too";
pub const START_SILENT: &str = "start without sound";
pub const START_USB: &str = "start with USB";
pub const NO_STAND_INS: &str = "no stand-in samples";
const LIGHT: &str = "light window";
const DARK: &str = "dark window";

const WINDOW: &str = "settings";
const SIZE: (f32, f32) = (680.0, 480.0);
const BAR: f32 = 56.0;

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Tab {
    #[default]
    General,
    Files,
    Sound,
}

/// What the Settings window shows and nothing else keeps.
#[derive(Default)]
pub struct Settings {
    open: bool,
    pub tab: Tab,
    pub scheme: ColorScheme,
    pub start_silent: bool,
    pub start_usb: bool,
    /// Whether to let agents in once there is a window.
    pub start_agents: bool,
    /// Whether the USB audio device was there when the window opened. Asking takes too long for every frame.
    usb_device: bool,
}

impl App {
    /// Takes up what was remembered.
    pub fn read_settings(&mut self) {
        self.labels = !self.remembers(LABELS_OFF);
        self.moves.show(self.remembers(MOVES));
        self.usb_sound = self.remembers(USB_SOUND);
        self.also = self.remembers(ALSO);
        self.stand_ins = !self.remembers(NO_STAND_INS);
        self.settings.start_silent = self.remembers(START_SILENT);
        self.settings.start_usb = self.remembers(START_USB);
        self.settings.start_agents = self.remembers(agents::ALLOWED);
        self.sound = !self.settings.start_silent;
        self.usb = self.settings.start_usb || self.usb_sound;
        self.settings.scheme = match () {
            _ if self.remembers(DARK) => ColorScheme::Dark,
            _ if self.remembers(LIGHT) => ColorScheme::Light,
            _ => ColorScheme::System,
        };
    }

    pub fn open_settings(&mut self, tx: &mut Tx) {
        if self.settings.open {
            return tx.focus_window(WINDOW);
        }
        self.settings.open = true;
        tx.open_shared_window(self.settings_window());
    }

    pub fn settings_window(&mut self) -> SharedWindowSpec<App> {
        self.settings.usb_device = usb_device::installed();
        if self.run.is_some() && !self.form_open {
            self.form = self.files.clone();
        }
        let mut options = WindowOptions::default();
        options.resizable = false;
        SharedWindowSpec::new(WINDOW, "Settings", SIZE, view)
            .options(options)
            .fit_content_height()
            .centered()
            .titlebar(Titlebar::new(BAR))
            .on_key(key_down)
            .on_open_failed(|s: &mut App, why, _| s.say(format!("Couldn't open Settings: {why}")))
            .on_close(|s: &mut App, _| s.settings.open = false)
    }

    fn show_tab(&mut self, tab: Tab) {
        self.settings.tab = tab;
    }

    pub fn set_scheme(&mut self, scheme: ColorScheme) {
        self.settings.scheme = scheme;
        self.remember(LIGHT, scheme == ColorScheme::Light);
        self.remember(DARK, scheme == ColorScheme::Dark);
        self.apply_scheme();
    }

    /// For the parts of the windows that macOS draws.
    pub fn apply_scheme(&self) {
        if let Some(handle) = self.handle.get() {
            handle.set_color_scheme(self.settings.scheme);
        }
    }

    pub fn dark(&self, system: bool) -> bool {
        match (std::env::var("TR8S_APPEARANCE").as_deref(), self.settings.scheme) {
            (Ok("dark"), _) => true,
            (Ok("light"), _) => false,
            (_, ColorScheme::Dark) => true,
            (_, ColorScheme::Light) => false,
            (_, ColorScheme::System) => system,
        }
    }

    pub fn set_start_silent(&mut self, on: bool) {
        self.settings.start_silent = on;
        self.remember(START_SILENT, on);
    }

    pub fn set_start_usb(&mut self, on: bool) {
        self.settings.start_usb = on;
        self.remember(START_USB, on);
    }

    /// The firmware lists its recordings only as it starts, so this waits for the next restart: one now would
    /// lose what isn't stored.
    pub fn set_stand_ins(&mut self, on: bool) {
        self.stand_ins = on;
        self.remember(NO_STAND_INS, !on);
    }
}

fn key_down(_: &mut App, event: &KeyEvent, tx: &mut Tx) -> bool {
    let close = event.key == Key::Escape;
    if close {
        tx.close_window();
    }
    close
}

fn view(app: &App, cx: &mut Cx<App>) -> El {
    let ui = Ui::new(app.dark(cx.system_dark()));
    let tab = |name, tab| (name, app.settings.tab == tab, tab);
    let tabs = choice(ui, "Settings", true, [tab("General", Tab::General), tab("Files", Tab::Files), tab("Sound", Tab::Sound)], App::show_tab);
    let page = match app.settings.tab {
        Tab::General => general(app, ui),
        Tab::Files => files(app, ui),
        Tab::Sound => sound(app, ui),
    };
    col()
        .w_full()
        .fill(ui.well)
        .on_drop_files(|s: &mut App, paths, _| {
            s.settings.tab = Tab::Files;
            for path in paths {
                s.place(&path, None);
            }
        })
        // The window's own buttons are at its left end.
        .child(row().w_full().h(BAR).center().fill(ui.chrome).window_drag().child(tabs))
        .child(hrule(ui))
        .child(page.w_full().px(28.0).pt(24.0).gap(28.0))
        // What the main window says, which may be covered. There is always room for it, so nothing jumps.
        .child(row().w_full().h(52.0).px(28.0).center_y().role("status").children(app.message.as_ref().map(|(m, _)| para(m.clone(), SMALL, ui.ink))))
}

fn general(app: &App, ui: Ui) -> El {
    let scheme = |name, scheme| (name, app.settings.scheme == scheme, scheme);
    let page = col().child(group(ui, "Window", vec![
        line(ui, "Appearance", "", Some(choice(
            ui,
            "Appearance",
            true,
            [scheme("System", ColorScheme::System), scheme("Light", ColorScheme::Light), scheme("Dark", ColorScheme::Dark)],
            App::set_scheme,
        ))),
        switch(ui, "Show keys on the panel", "A yellow label on every control, as with ⌘K.", app.labels, true, |s, _| s.toggle_labels()),
        switch(ui, "Show moves on the panel", "Lights up each button, knob and fader as you or an agent works it, as with ⇧⌘K.", app.moves.shown, true, |s, _| s.toggle_moves()),
    ]));
    let saved = match &app.folder {
        Some(_) => line(
            ui,
            "What the emulator keeps",
            "What you store with WRITE, imported samples and these settings.",
            Some(button(ui, "Show in Finder", false, |s: &mut App, tx| s.show_folder(tx))),
        ),
        None => line(ui, "Nothing is kept", "Saving is off (--no-save), so these settings last until you quit.", None),
    };
    page.child(group(ui, "Saved on this Mac", vec![saved])).child(group(ui, "Agents", agents(app, ui)))
}

fn agents(app: &App, ui: Ui) -> Vec<El> {
    let on = app.agents.is_some();
    let about = "Programs on this Mac such as Claude Code can then see and work everything here, open files and save new ones. They can't turn on the microphone.";
    let mut lines = vec![switch(ui, "Let agents use the emulator", about, on, true, App::set_agents)];
    if on {
        let here = match app.agents.as_ref().map_or(0, agents::Server::connected) {
            0 => "None is connected now.".to_string(),
            1 => "One is connected now.".into(),
            n => format!("{n} are connected now."),
        };
        let copy = |name: &'static str, program: &'static str| {
            button(ui, name, false, move |s: &mut App, tx| {
                tx.copy(agents::setup(program));
                s.say("Copied. Run it once in a terminal, then start a new session there.");
            })
        };
        let buttons = row().gap(8.0).child(copy("Claude Code", "claude")).child(copy("Codex", "codex")).child(button(ui, "Guide", false, |s: &mut App, tx| s.read_guide(crate::AGENTS, tx)));
        lines.push(line(ui, "Copy the command that adds it", &here, Some(buttons)));
    }
    lines
}

/// The same choices as the form in the main window. They wait for a restart, which would lose edits.
fn files(app: &App, ui: Ui) -> El {
    let running = app.run.is_some();
    let changed = app.form != app.files;
    let mut foot = row().w_full().min_h(28.0).center_y().gap(8.0);
    let note = if running && changed { "Restarting loses edits that you haven't stored with WRITE." } else { "You can also drop files here. They are remembered for next time." };
    foot = foot.child(col().grow(1.0).flex_basis(0.0).min_w(0.0).child(para(note, SMALL, ui.dim)));
    if running && changed {
        foot = foot.child(button(ui, "Undo Changes", false, |s: &mut App, _| s.form = s.files.clone()));
    }
    if app.form.firmware.is_some() && (changed || !running) {
        foot = foot.child(button(ui, if running { "Restart With These" } else { "Start" }, true, |s: &mut App, _| s.start_form()));
    }
    let slots = files::SLOTS.into_iter().map(|slot| files::slot_row(app, ui, slot)).collect();
    col()
        .child(col().w_full().gap(12.0).child(group(ui, "Files the TR-8S runs from", slots)).child(foot))
        .child(group(ui, "Samples you don't have", vec![switch(
            ui,
            "Play stand-ins for missing samples",
            "Some drums, such as the 909 cymbals, are recordings from the samples file. If it lacks one, a made-up sound plays; with this off, that drum is silent. A change takes effect when the TR-8S restarts.",
            app.stand_ins,
            true,
            App::set_stand_ins,
        )]))
}

fn sound(app: &App, ui: Ui) -> El {
    let s = &app.settings;
    let to_usb = app.usb_sound;
    let from_mac = app.from_mac.is_some() || app.opening_from_mac.is_some();
    let usb_note = if s.usb_device {
        "The USB audio device has a channel for each drum, for recording in a music program."
    } else {
        "To send it to a music program, install the USB audio device first: run “make install” in the emulator's usb-device folder."
    };
    col()
        .child(group(ui, "Sound", vec![
            switch(ui, "Play sound when the app starts", "The loudspeaker button turns it on and off at any time.", !s.start_silent, true, |s, on| s.set_start_silent(!on)),
            line(ui, "Play through", usb_note, Some(choice(
                ui,
                "Play through",
                s.usb_device || to_usb,
                [("This Mac", !to_usb, false), ("USB", to_usb, true)],
                App::send_sound_to_usb,
            ))),
            switch(ui, "Also play on this Mac", "While sound goes to USB.", app.also, to_usb, |s, _| s.toggle_also()),
            switch(
                ui,
                "Take sound from music programs",
                "They play to the USB audio device, and you hear it with the drums. macOS asks for the microphone. Off again at the next start.",
                from_mac,
                s.usb_device && app.run.is_some() || from_mac,
                App::set_from_mac,
            ),
        ]))
        .child(group(ui, "USB", vec![switch(
            ui,
            "Connect USB when the app starts",
            if to_usb { "Always so while sound goes to USB." } else { "For MIDI over USB with other Mac programs." },
            s.start_usb || to_usb,
            !to_usb,
            App::set_start_usb,
        )]))
}

fn group(ui: Ui, title: &str, lines: Vec<El>) -> El {
    let mut card = col().w_full().radius(8.0).fill(ui.chrome).border(1.0, ui.rule);
    for (n, line) in lines.into_iter().enumerate() {
        if n > 0 {
            card = card.child(el().w_full().px(16.0).child(hrule(ui)));
        }
        card = card.child(line);
    }
    col().w_full().gap(10.0).child(t(title, STRONG, ui.ink)).child(card)
}

fn line(ui: Ui, name: &str, about: &str, control: Option<El>) -> El {
    let mut words = col().grow(1.0).flex_basis(0.0).min_w(0.0).gap(4.0).child(t(name, BODY, ui.ink));
    if !about.is_empty() {
        words = words.child(para(about, SMALL, ui.dim));
    }
    row().w_full().min_h(52.0).px(16.0).py(12.0).gap(24.0).center_y().child(words).children(control)
}

/// A line that turns something on or off, wherever it is clicked.
fn switch(ui: Ui, name: &'static str, about: &str, on: bool, enabled: bool, set: impl Fn(&mut App, bool) + 'static) -> El {
    let knob = el().absolute(if on { 18.0 } else { 2.0 }, 2.0).size(18.0, 18.0).radius(9.0).fill(Color::WHITE);
    let track = el().size(38.0, 22.0).radius(11.0).fill(if on { ui.accent } else { ui.key_edge }).child(knob).a11y_hidden();
    let line = line(ui, name, about, Some(track)).key(name).role("switch").label(name).checked(on);
    if enabled { line.focusable(true).on_press(move |s: &mut App| set(s, !on)) } else { line.disabled(true).opacity(0.45) }
}

/// One of a few, side by side.
fn choice<T: Copy + 'static, const N: usize>(ui: Ui, name: &'static str, enabled: bool, options: [(&'static str, bool, T); N], set: fn(&mut App, T)) -> El {
    let group = row().key(name).role("radiogroup").label(name).px(2.0).py(2.0).gap(2.0).radius(7.0).fill(ui.track);
    let group = group.children(options.into_iter().map(|(title, chosen, value)| {
        let part = el()
            .key(title)
            .role("radio")
            .label(title)
            .checked(chosen)
            .h(24.0)
            .px(12.0)
            .center()
            .radius(5.0)
            .fill(if chosen { ui.knob } else { Color::TRANSPARENT })
            .child(t(title, BODY, ui.ink).a11y_hidden());
        if enabled { part.focusable(true).on_press(move |s: &mut App| set(s, value)) } else { part.disabled(true) }
    }));
    if enabled { group } else { group.opacity(0.45) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::live::To;

    #[test]
    fn settings_are_there_at_the_next_start() {
        let dir = std::env::temp_dir().join(format!("tr8s-app-settings-{}", std::process::id()));
        let start = || {
            let mut app = App::new();
            app.folder = Some(dir.clone());
            app.read_settings();
            app
        };
        let mut app = start();
        assert!(app.labels && !app.moves.shown && app.sound && app.stand_ins && !app.usb && !app.also);
        assert_eq!(app.settings.scheme, ColorScheme::System);
        app.set_scheme(ColorScheme::Light);
        app.set_scheme(ColorScheme::Dark);
        app.toggle_labels();
        app.toggle_moves();
        app.set_start_silent(true);
        app.set_start_usb(true);
        app.set_stand_ins(false);
        assert!(app.sound && !app.usb, "only the next start is different");

        let mut app = start();
        assert!(!app.labels && app.moves.shown && !app.sound && !app.stand_ins && app.usb && !app.usb_sound);
        assert!(app.dark(false));
        app.set_scheme(ColorScheme::System);
        app.set_start_silent(false);
        app.set_start_usb(false);
        app.set_stand_ins(true);
        app.toggle_labels();
        app.toggle_moves();
        app.send_sound_to_usb(true);
        app.toggle_also();

        let app = start();
        assert!(app.labels && !app.moves.shown && app.sound && app.stand_ins && app.also);
        assert!(app.usb && app.output() == Some(To::Usb), "sound to USB needs the cable");
        assert_eq!(app.settings.scheme, ColorScheme::System);
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn files_wait_for_a_restart_and_follow_the_ones_that_run() {
        use crate::recent::Files;
        let (Some(image), Some(samples)) = (crate::tests::image(), crate::tests::local("sample-flash.bin")) else { return };
        let mut app = App::new();
        app.sound = false;
        app.open(std::slice::from_ref(&image));
        let alone = Files { firmware: Some(image), ..Default::default() };
        assert_eq!(app.form, alone);
        app.settings_window();
        app.place(&samples, Some(files::Slot::Samples));
        assert!(app.nor.is_none() && app.files == alone, "nothing changes before the restart");
        app.start_form();
        assert!(app.nor.is_some() && app.form == app.files && app.files != alone);
        // Opened elsewhere while Settings is open.
        app.files.samples = None;
        app.restart();
        assert_eq!(app.form, alone);
    }

    #[test]
    fn choosing_where_sound_goes_does_not_turn_it_on() {
        let mut app = App::new();
        app.toggle_sound();
        app.send_sound_to_usb(true);
        assert!(app.usb && app.usb_sound && app.output().is_none());
        app.send_sound_to_usb(false);
        assert!(!app.usb_sound && app.output().is_none());
    }
}
