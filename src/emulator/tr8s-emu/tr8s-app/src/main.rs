//! TR-8S: runs the v3.00 firmware image and shows its front panel.
mod agents;
mod awake;
mod engine;
mod files;
mod hands;
mod input;
mod inspector;
mod keeper;
mod keys;
mod lcd;
mod live;
mod log;
mod report;
mod midi;
mod moves;
mod panel;
mod recent;
mod settings;
mod sound;
mod usb_device;
mod theme;

use hands::By;
use input::{Listening, Plug};
use keeper::Keeper;
use live::To;
use recent::{Kind, Recent};
use settings::{ALSO, LABELS_OFF, MOVES, USB_SOUND};
use engine::{Command, Details, Engine, FLASH_SIZE, Frame, Media, Runner, Slot, Take};
use rune::{App as Window, AppHandle, AppSpec, CloseResponse, Color, Cx, El, FileDialogError, FileDialogOptions, Key, KeyEvent, MenuItem, Mods, Titlebar, Tx, Waker, col, el, row};
use std::cell::{Cell, OnceCell};
use std::rc::Rc;
use std::path::{Path, PathBuf};
use std::sync::mpsc::{Receiver, channel};
use std::sync::Arc;
use std::time::{Duration, Instant};
use theme::*;
use usb_device::FromMac;
use tr8s_emu::card::{self, Card};
use tr8s_emu::front;
use tr8s_emu::memory::{self, Memory};

const MIX_ONLY: &str = "USB has the drums only in the mix, on channels 1 and 2. For a channel each, set USB Audio in UTILITY to INDIV, and store that with WRITE, System.";
const TOOLBAR: f32 = 52.0;
/// Megabytes. The firmware formats it as FAT16, and as a file it takes only the space that's used.
const BLANK_CARD: u32 = 2048;
/// No firmware or memory dump is larger, so a file that is must be a card.
const LARGEST_DUMP: u64 = 64 << 20;

pub struct Run {
    pub engine: Box<dyn Drive>,
    pub media: Media,
    name: String,
    /// Stopped for a picture.
    still: bool,
}

/// A live machine, or a finished one for a picture.
pub trait Drive {
    fn send(&self, command: Command);
    fn frame(&self) -> Frame;
    fn details(&self) -> Details;
    fn take(&self) -> Option<Take>;
    /// Why there is no sound, once.
    fn silent(&self) -> Option<String>;
    /// Something to tell the user, once.
    fn news(&self) -> Option<String>;
}

impl Drive for Engine {
    fn send(&self, command: Command) {
        Engine::send(self, command)
    }
    fn frame(&self) -> Frame {
        Engine::frame(self)
    }
    fn details(&self) -> Details {
        Engine::details(self)
    }
    fn take(&self) -> Option<Take> {
        Engine::take(self)
    }
    fn silent(&self) -> Option<String> {
        Engine::silent(self)
    }
    fn news(&self) -> Option<String> {
        Engine::news(self)
    }
}

/// What a machine showed when it was stopped.
struct Still(Frame, Details);

impl Drive for Still {
    fn send(&self, _: Command) {}
    fn frame(&self) -> Frame {
        self.0.clone()
    }
    fn details(&self) -> Details {
        self.1.clone()
    }
    fn take(&self) -> Option<Take> {
        None
    }
    fn silent(&self) -> Option<String> {
        None
    }
    fn news(&self) -> Option<String> {
        None
    }
}

pub struct App {
    pub run: Option<Run>,
    frame: Frame,
    details: Details,
    pub hands: hands::Hands,
    /// Whether every control shows its key.
    pub labels: bool,
    pub moves: moves::Moves,
    pub values: [u8; 0x36],
    pub dials: [i32; 2],
    pub pad_down: bool,
    scrolled: f32,
    /// Saved memory to start the next run with.
    flash: Option<Arc<Vec<u8>>>,
    nor: Option<Arc<Vec<u8>>>,
    /// Where to keep what the firmware writes. Without it, that is lost at the end.
    folder: Option<PathBuf>,
    /// Files opened to start from, which are never written over.
    originals: Vec<PathBuf>,
    /// The files this run started from.
    files: recent::Files,
    /// The files chosen for the next run, and whether that form covers the one going on.
    form: recent::Files,
    form_open: bool,
    /// Files opened lately, newest first.
    recent: Arc<Vec<recent::Recent>>,
    /// The SD card in the slot. It stays there when the machine starts again.
    pub slot: Option<Slot>,
    /// What is in EXT IN. It stays there when the machine starts again.
    pub plug: Option<Plug>,
    /// The next thing for EXT IN while it gets ready: a file to read, or the Mac's input, which waits for
    /// the permission to use it.
    opening: Option<Receiver<Result<Plug, String>>>,
    /// The file that is getting ready.
    opening_file: Option<PathBuf>,
    /// Tells how saving the card went, while that goes on.
    saving: Option<Receiver<String>>,
    inspecting: bool,
    pub tab: inspector::Tab,
    message: Option<(String, Instant)>,
    waker: Option<Waker>,
    handle: Rc<OnceCell<AppHandle<App>>>,
    settings: settings::Settings,
    /// Lets agents in while it's there.
    agents: Option<agents::Server>,
    /// How often the machine was started.
    starts: u64,
    /// Whether to play what the DSPs make.
    sound: bool,
    /// Whether to play made-up sounds for recordings the sample dump lacks, from the next start of the machine.
    stand_ins: bool,
    /// Whether the USB cable is in. The computer on it is simulated, and joined to the Mac's MIDI.
    usb: bool,
    /// Whether sound goes to the USB audio device and not the loudspeakers.
    usb_sound: bool,
    /// Whether the user has seen that the drums have no USB channels of their own.
    told_mix_only: bool,
    /// Whether the loudspeakers play too while it does.
    also: bool,
    /// What other Mac programs play to the TR-8S over USB, if it takes that. It goes on when the machine
    /// starts again.
    from_mac: Option<FromMac>,
    /// The same while it gets ready, which waits for the permission to use sound inputs.
    opening_from_mac: Option<Receiver<Result<FromMac, String>>>,
    /// The last recording, and its playback while that lasts.
    take: Option<Take>,
    player: Option<sound::Player>,
    /// Menu state last sent to the menu bar.
    menu: Option<Menu>,
    focused: Cell<bool>,
    full_screen: Cell<bool>,
    size: Cell<(f32, f32)>,
}

impl App {
    fn new() -> Self {
        let mut values = [128; 0x36];
        values[front::K_FILL_IN as usize] = 0;
        App {
            run: None,
            frame: Frame::default(),
            details: Details::default(),
            hands: Default::default(),
            labels: false,
            moves: Default::default(),
            values,
            dials: [0; 2],
            pad_down: false,
            scrolled: 0.0,
            flash: None,
            nor: None,
            folder: None,
            originals: vec![],
            files: Default::default(),
            form: Default::default(),
            form_open: false,
            recent: Default::default(),
            slot: None,
            plug: None,
            opening: None,
            opening_file: None,
            saving: None,
            inspecting: false,
            tab: Default::default(),
            message: None,
            waker: None,
            handle: Default::default(),
            settings: Default::default(),
            agents: None,
            starts: 0,
            sound: true,
            stand_ins: true,
            usb: false,
            usb_sound: false,
            told_mix_only: false,
            also: false,
            from_mac: None,
            opening_from_mac: None,
            take: None,
            player: None,
            menu: None,
            focused: Cell::new(true),
            full_screen: Cell::new(false),
            size: Cell::new((0.0, 0.0)),
        }
    }

    fn say(&mut self, text: impl Into<String>) {
        self.message = Some((text.into(), Instant::now()));
    }

    /// What was chosen in a dialog, if one was. A dialog that couldn't be shown says why.
    fn picked<T>(&mut self, answer: Result<Option<T>, FileDialogError>) -> Option<T> {
        answer.unwrap_or_else(|e| {
            self.say(format!("Couldn't show the file dialog: {e}"));
            None
        })
    }

    /// Open files by what they are: firmware, a boot flash dump, or a sample flash dump. The current
    /// run carries on if none can be used.
    fn open(&mut self, paths: &[PathBuf]) {
        let mut firmware = None;
        let mut memory = false;
        let mut kept = None;
        for path in paths {
            let name = file_name(path);
            if path.extension().is_some_and(|e| e.eq_ignore_ascii_case("wav")) {
                self.plug_file(path);
                continue;
            }
            if path.extension().is_some_and(|e| e.eq_ignore_ascii_case("img")) || std::fs::metadata(path).is_ok_and(|m| m.len() > LARGEST_DUMP) {
                self.insert_card(&path.to_string_lossy());
                continue;
            }
            let bytes = match std::fs::read(path) {
                Ok(b) => b,
                Err(e) => return self.say(format!("Couldn't open {name}: {e}")),
            };
            self.originals.push(path.clone());
            if Memory::is_one(&bytes) {
                match Memory::read(&bytes) {
                    Ok(m) => kept = Some(m),
                    Err(e) => return self.say(format!("Couldn't open {name}: {e}.")),
                }
                self.note(Kind::File, path);
                continue;
            }
            match files::slot_of(&bytes) {
                Some(files::Slot::Memory) => {
                    self.flash = Some(Arc::new(bytes));
                    self.files.flash = Some(path.clone());
                    memory = true;
                }
                Some(files::Slot::Samples) => {
                    self.nor = Some(Arc::new(bytes));
                    self.files.samples = Some(path.clone());
                    self.note(Kind::Samples, path);
                    memory = true;
                    continue;
                }
                _ => {
                    match Media::firmware(bytes) {
                        Ok(media) => firmware = Some((media, name)),
                        Err(e) => return self.say(format!("Couldn't open {name}: {e}.")),
                    }
                    self.files.firmware = Some(path.clone());
                }
            }
            self.note(Kind::File, path);
        }
        match (firmware, &self.run) {
            (Some((media, name)), _) => self.start_with(media, name, kept),
            (None, Some(run)) if memory || kept.is_some() => {
                let (media, name) = (run.media.clone(), run.name.clone());
                self.start_with(media, name, kept);
            }
            (None, None) if kept.is_some() => self.say("Open the firmware and the dump that this memory was saved with first."),
            (None, None) if memory => self.say("Memory loaded. Now open the firmware."),
            _ => {}
        }
    }

    fn open_samples(&mut self, path: &Path) {
        match std::fs::read(path) {
            Ok(b) => {
                self.originals.push(path.into());
                self.nor = Some(Arc::new(b));
                self.files.samples = Some(path.into());
                self.note(Kind::Samples, path);
            }
            Err(e) => return self.say(format!("Couldn't open {}: {e}", file_name(path))),
        }
        self.restart();
    }

    /// Puts in a card: an image's path, or `blank:MB`. The machine works on a copy of an image.
    fn insert_card(&mut self, name: &str) {
        if self.slot.is_some() {
            return self.say("There is a card in the slot. Eject it first.");
        }
        let card = match Card::named(name) {
            Ok(c) => c.share(),
            Err(e) => return self.say(format!("Couldn't insert {}: {e}", file_name(name.as_ref()))),
        };
        let slot = Slot { name: name.into(), card };
        self.say(match name.strip_prefix("blank:") {
            Some(_) => format!("Blank {} card inserted. Format it under UTILITY, SD CARD.", slot.about()),
            None => format!("{} inserted. The file stays as it is until you save the card.", file_name(name.as_ref())),
        });
        if !name.starts_with("blank:") {
            self.note(Kind::Card, name.as_ref());
        }
        self.send(Command::Card(Some(slot.clone())));
        self.slot = Some(slot);
    }

    fn eject_card(&mut self) {
        if self.slot.take().is_some() {
            self.send(Command::Card(None));
        }
    }

    /// Plays a WAV file into EXT IN, over and over.
    fn plug_file(&mut self, path: &Path) {
        let path = path.to_path_buf();
        let file = path.clone();
        self.get_ready(move || Plug::file(&path).map_err(|e| format!("Couldn't play {}: {e}", file_name(&path))));
        self.opening_file = Some(file);
    }

    /// Opens the Mac's own sound input. This is the only place that does, as macOS then asks for the
    /// microphone.
    fn listen(&mut self) {
        self.get_ready(|| Listening::open().map(Plug::Live).map_err(|e| format!("Couldn't use the Mac's sound input: {e}")));
    }

    fn get_ready(&mut self, open: impl FnOnce() -> Result<Plug, String> + Send + 'static) {
        let (tx, rx) = channel();
        self.opening = Some(rx);
        self.opening_file = None;
        std::thread::spawn(move || drop(tx.send(open())));
    }

    fn plug(&mut self, plug: Option<Plug>) {
        // Whatever is still opening closes again once nobody waits for it.
        self.opening = None;
        self.plug = plug;
        self.send(Command::ExtIn(self.plug.clone()));
    }

    /// Plugs in what has got ready, and notices when the Mac's input goes away. Says whether anything changed.
    fn check_input(&mut self) -> bool {
        match self.opening.as_ref().map(Receiver::try_recv) {
            Some(Ok(Ok(plug))) => {
                self.say(match &plug {
                    Plug::File { .. } => format!("Playing {} into EXT IN. The EXT IN knob sets its level.", plug.about()),
                    Plug::Live(_) => "The Mac's sound input is in EXT IN. Use headphones, or the microphone picks up the loudspeakers.".into(),
                });
                if let Some(path) = self.opening_file.take() {
                    self.note(Kind::File, &path);
                }
                self.plug(Some(plug));
                return true;
            }
            Some(Ok(Err(e))) => {
                self.opening = None;
                self.say(e);
                return true;
            }
            _ => {}
        }
        if let Some(Plug::Live(live)) = &self.plug
            && let Some(why) = live.lost()
        {
            self.say(format!("The Mac's sound input stopped: {why}"));
            self.plug(None);
            return true;
        }
        false
    }

    /// Writes the card to an image while the machine goes on.
    fn save_card(&mut self, path: PathBuf) {
        let Some(slot) = self.slot.clone() else { return };
        let (tx, rx) = channel();
        self.saving = Some(rx);
        std::thread::spawn(move || {
            let name = file_name(&path);
            let _ = tx.send(match card::save(&slot.card, &path) {
                Ok(()) => format!("Saved the card as {name}."),
                Err(e) => format!("Couldn't save {name}: {e}"),
            });
        });
    }

    /// Tells how saving the card went, once it's done. Says whether anything changed.
    fn check_saving(&mut self) -> bool {
        let Some(Ok(how)) = self.saving.as_ref().map(Receiver::try_recv) else { return false };
        self.saving = None;
        self.say(how);
        true
    }

    /// Collects a finished recording. Says whether there was one.
    fn check_take(&mut self) -> bool {
        let Some(take) = self.run.as_ref().and_then(|r| r.engine.take()) else { return false };
        if take.is_empty() {
            self.say("The recording was too short to keep.");
        } else {
            self.say(format!("Recorded {:.1} s. Save it with ⌘S.", take.len() as f64 / tr8s_emu::dsp::SAMPLE_HZ as f64));
            self.take = Some(take);
        }
        true
    }

    /// Passes on what the machine has to say. Says whether there was anything.
    fn check_news(&mut self) -> bool {
        let Some(news) = self.run.as_ref().and_then(|r| r.engine.news()) else { return false };
        self.say(news);
        true
    }

    fn start(&mut self, media: Media, name: String) {
        self.start_with(media, name, None);
    }

    /// Starts from the dumps and what was kept of the runs before, or from `kept` instead of that.
    fn start_with(&mut self, mut media: Media, name: String, kept: Option<Memory>) {
        // The last run saves its memory first.
        self.run = None;
        self.starts += 1;
        self.form_open = false;
        self.form = self.files.clone();
        self.remember_files();
        media.flash = self.flash.clone();
        let (keeper, news) = self.keeper(&media, kept);
        media.memory = keeper.as_ref().map(|k| k.memory().clone());
        media.nor = self.nor.clone();
        media.stand_ins = self.stand_ins;
        let waker = self.waker.clone();
        let engine = Engine::start(media.clone(), keeper, move || {
            if let Some(w) = &waker {
                w();
            }
        });
        // The knobs stay where they are, as they would on the device.
        for (id, &v) in self.values.iter().enumerate() {
            engine.send(Command::Value(id as u8, v));
        }
        if let Some(slot) = &self.slot {
            engine.send(Command::Card(Some(slot.clone())));
        }
        if let Some(plug) = &self.plug {
            engine.send(Command::ExtIn(Some(plug.clone())));
        }
        engine.send(Command::Also(self.also));
        engine.send(Command::Sound(self.output()));
        if self.usb {
            engine.send(Command::Usb(true));
        }
        if self.from_mac.is_some() {
            engine.send(Command::FromMac(self.from_mac.clone()));
        }
        // A latched button is down as the power comes on, as if someone held it. So is one that an agent holds.
        self.hands.keep_latches();
        for id in self.hands.down().into_iter().filter(|&id| id != hands::PAD) {
            engine.send(Command::Button(id, true));
        }
        self.frame = Frame::default();
        self.details = Details::default();
        self.message = None;
        if let Some(news) = news {
            self.say(news);
        } else if media.usbdiag {
            self.say(if self.usb { "This is usbdiag, which only talks over USB." } else { "This is usbdiag, which only talks over USB. Choose Device > Connect USB." });
        } else if !media.known {
            self.say("This isn't the v3.00 image, so some of the hardware may be wrong for it.");
        } else if media.flash.is_none() {
            self.say("Started with an empty memory. Open a memory dump for your own kits and patterns.");
        }
        self.run = Some(Run { engine: Box::new(engine), media, name, still: false });
    }

    /// Finds what was kept for this firmware and dump, and something to say about it.
    fn keeper(&self, media: &Media, kept: Option<Memory>) -> (Option<Keeper>, Option<String>) {
        let Some(folder) = &self.folder else {
            return (None, kept.map(|_| "Saved memory can't be opened while saving is off.".into()));
        };
        let dump = memory::sum_of(media.flash.as_ref().map(|f| &f[..]));
        let (mut keeper, news) = match Keeper::open(folder, memory::sum(&media.image), dump) {
            Ok(k) => k,
            Err(e) => return (None, Some(format!("Kits and patterns won't be saved: {e}."))),
        };
        let Some(kept) = kept else { return (Some(keeper), news) };
        if kept.dump != dump {
            return (Some(keeper), Some("That memory was saved with another boot flash dump. Open that one first.".into()));
        }
        let news = match keeper.adopt(kept) {
            Ok(Some(aside)) => format!("Opened the saved memory. What was there before is now {}.", file_name(&aside)),
            Ok(None) => "Opened the saved memory.".into(),
            Err(e) => format!("Couldn't open the saved memory: {e}"),
        };
        (Some(keeper), Some(news))
    }

    /// Starts again as if nothing had ever been saved, but keeps what was.
    fn restart_original(&mut self) {
        let (Some(run), Some(folder)) = (self.run.take(), self.folder.clone()) else { return };
        let (media, name) = (run.media.clone(), run.name.clone());
        // Dropping it saves the last changes, and lets go of the file.
        drop(run);
        let dump = memory::sum_of(self.flash.as_ref().map(|f| &f[..]));
        let aside = Keeper::open(&folder, memory::sum(&media.image), dump).and_then(|(mut k, _)| k.forget().map_err(|e| e.to_string()));
        self.start(media, name);
        match aside {
            Ok(Some(aside)) => self.say(format!("This is the original memory. To get your changes back, open {}.", file_name(&aside))),
            Ok(None) => {}
            Err(e) => self.say(format!("Couldn't go back to the original memory: {e}")),
        }
    }

    /// Writes the boot flash as it is now to a file like a dump.
    fn save_dump(&mut self, path: PathBuf) {
        let real = |p: &Path| std::fs::canonicalize(p).ok();
        if real(&path).is_some_and(|to| self.originals.iter().any(|p| real(p) == Some(to.clone()))) {
            return self.say(format!("{} is a file you started from. Choose another name, so that it stays as it was.", file_name(&path)));
        }
        self.send(Command::Dump(path));
    }

    fn restart(&mut self) {
        if let Some(run) = &self.run {
            let (media, name) = (run.media.clone(), run.name.clone());
            self.start(media, name);
        }
    }

    fn close(&mut self) {
        self.run = None;
        self.hands = Default::default();
        self.message = None;
    }

    fn toggle_pause(&mut self) {
        self.frame.paused = !self.frame.paused;
        self.send(Command::Pause(self.frame.paused));
    }

    fn toggle_sound(&mut self) {
        self.sound = !self.sound;
        if !self.sound && self.frame.recording.is_some() {
            self.toggle_recording();
        }
        self.send(Command::Sound(self.output()));
    }

    fn output(&self) -> Option<To> {
        self.sound.then_some(if self.usb_sound { To::Usb } else { To::Speakers })
    }

    fn toggle_also(&mut self) {
        self.also = !self.also;
        self.send(Command::Also(self.also));
        self.remember(ALSO, self.also);
        if self.also {
            self.say("The mix plays here too. If your music program monitors these channels, you will hear it twice.");
        }
    }

    fn send_sound_to_usb(&mut self, on: bool) {
        self.usb_sound = on;
        if self.usb_sound && !self.usb {
            self.usb = true;
            self.send(Command::Usb(true));
        }
        self.send(Command::Sound(self.output()));
        if self.usb_sound {
            self.say(format!("Sound goes to the input “{}”: record or monitor it in a music program. The drums have their own channels once USB Audio in UTILITY is INDIV.", usb_device::NAME));
        }
        // One that can't work isn't worth trying again at every start.
        self.remember(USB_SOUND, self.usb_sound && usb_device::installed());
    }

    /// Notices when sound can't play where it should. Says whether anything changed.
    fn check_sound(&mut self) -> bool {
        let Some(why) = self.run.as_ref().and_then(|r| r.engine.silent()) else { return false };
        if self.usb_sound {
            // Better heard here than nowhere. The choice is kept for the next start.
            self.usb_sound = false;
            self.send(Command::Sound(self.output()));
            self.say(format!("Sound plays on this Mac, as it couldn't go to USB: {why}."));
        } else {
            self.sound = false;
            self.say(format!("Couldn't play sound: {why}"));
        }
        true
    }

    /// Tells once that USB has no drum on its own. Other messages come first, and it stays until the window
    /// is looked at, as a music program may cover it.
    fn warn_mix_only(&mut self) -> bool {
        if !self.frame.mix_only || self.told_mix_only || self.message.is_some() {
            return false;
        }
        self.told_mix_only = self.focused.get();
        self.say(MIX_ONLY);
        true
    }

    fn toggle_usb(&mut self) {
        self.usb = !self.usb;
        self.send(Command::Usb(self.usb));
        if !self.usb && self.usb_sound {
            self.usb_sound = false;
            self.send(Command::Sound(self.output()));
            self.remember(USB_SOUND, false);
        }
        if !self.usb {
            self.stop_from_mac();
        }
    }

    /// Lets other Mac programs play to the TR-8S, or stops that. Like `listen`, only this makes macOS ask
    /// for the microphone.
    fn set_from_mac(&mut self, on: bool) {
        if !on {
            return self.stop_from_mac();
        }
        let (tx, rx) = channel();
        self.opening_from_mac = Some(rx);
        std::thread::spawn(move || drop(tx.send(FromMac::open())));
    }

    fn stop_from_mac(&mut self) {
        // One that is still opening closes again once nobody waits for it.
        self.opening_from_mac = None;
        if self.from_mac.take().is_some() {
            self.send(Command::FromMac(None));
        }
    }

    /// Passes on what other Mac programs play once that has got ready. Says whether anything changed.
    fn check_from_mac(&mut self) -> bool {
        let Some(Ok(opened)) = self.opening_from_mac.as_ref().map(Receiver::try_recv) else { return false };
        self.opening_from_mac = None;
        match opened {
            Ok(from) => {
                if !self.usb {
                    self.usb = true;
                    self.send(Command::Usb(true));
                }
                self.send(Command::FromMac(Some(from.clone())));
                self.from_mac = Some(from);
                self.say(format!("Music programs can play to the output “{}”, channels 1 and 2. Turn them down there if they drown the drums.", usb_device::NAME));
            }
            Err(why) => self.say(format!("Couldn't take sound over USB: {why}.")),
        }
        true
    }

    fn toggle_recording(&mut self) {
        let on = self.frame.recording.is_none();
        self.player = None;
        if on && self.frame.paused {
            self.toggle_pause();
        }
        if on && !self.sound {
            self.toggle_sound();
        }
        self.frame.recording = on.then_some(0);
        self.send(Command::Record(on));
    }

    fn toggle_playback(&mut self) {
        if self.player.take().is_some() {
            return;
        }
        let Some(take) = &self.take else { return };
        match sound::Player::start(take.clone()) {
            Ok(p) => self.player = Some(p),
            Err(e) => self.say(format!("Couldn't play the recording: {e}")),
        }
    }

    fn menu_state(&self) -> Menu {
        Menu {
            recent: self.recent.clone(),
            full_screen: self.full_screen.get(),
            running: self.run.is_some(),
            paused: self.frame.paused,
            inspecting: self.inspecting,
            sound: self.sound,
            usb: self.usb,
            plugged: self.plug.is_some(),
            opening: self.opening.is_some(),
            recording: self.frame.recording.is_some(),
            recorded: self.take.is_some(),
            playing: self.player.is_some(),
            card: self.slot.is_some(),
            kept: self.frame.kept,
            unsaved: self.slot.as_ref().is_some_and(Slot::unsaved),
            saving: self.saving.is_some(),
            labels: self.labels,
            moves: self.moves.shown,
            armed: self.hands.armed,
            latched: !self.hands.latches().is_empty(),
        }
    }

    fn toggle_inspector(&mut self, tx: &mut Tx) {
        self.inspecting = !self.inspecting;
        let (width, height) = self.size.get();
        let wanted = panel::MIN.0 + inspector::WIDTH + 1.0;
        if self.inspecting && width < wanted {
            tx.resize_window((wanted, height));
        }
        if let Some(run) = &self.run {
            self.details = run.engine.details();
        }
    }

    fn read_guide(&mut self, path: &str, tx: &mut Tx) {
        let opened = guide(path).map_err(|e| e.to_string()).and_then(|p| tx.open_path(p).map_err(|e| e.to_string()));
        if let Err(e) = opened {
            self.say(format!("Can't open the guide: {e}"));
        }
    }

    /// The Mac's own panel. What isn't set here is from the bundle: the icon, and the text in Credits.html.
    fn about(&mut self) {
        let (version, build) = VERSION.trim_end_matches(')').split_once(" (").unwrap_or((VERSION, ""));
        if let Err(e) = rune::AboutPanel::new().name("TR-8S Emulator").version(version).build(build).show() {
            self.say(format!("Can't show the version: {e}. It is {VERSION}."));
        }
    }

    /// The licences of all that is in the app, which the Makefile puts beside it. Without that, only ours.
    fn read_notices(&mut self, tx: &mut Tx) {
        let beside = std::env::current_exe().ok().and_then(|exe| exe.parent()?.join("../Resources/Notices.txt").canonicalize().ok());
        self.read_guide(beside.as_deref().and_then(Path::to_str).unwrap_or(LICENCE), tx);
    }

    /// Shows where the app keeps things in Finder.
    fn show_folder(&mut self, tx: &mut Tx) {
        let Some(folder) = &self.folder else { return };
        // Nothing has been saved before the first time.
        let shown = std::fs::create_dir_all(folder).map_err(|e| e.to_string()).and_then(|()| tx.open_path(folder).map_err(|e| e.to_string()));
        if let Err(e) = shown {
            self.say(format!("Can't show the folder: {e}"));
        }
    }

    fn save_report(&mut self, path: &Path) {
        let done = report::make().and_then(|text| std::fs::write(path, text).map_err(|e| e.to_string()));
        self.say(match done {
            Ok(()) => "Report saved. Write what went wrong at its top. It has no firmware, kits or sounds in it.".into(),
            Err(e) => format!("Can't save the report: {e}"),
        });
    }

    fn toggle_labels(&mut self) {
        self.labels = !self.labels;
        self.remember(LABELS_OFF, !self.labels);
    }

    fn toggle_moves(&mut self) {
        self.moves.show(!self.moves.shown);
        self.remember(MOVES, self.moves.shown);
    }

    fn remembers(&self, setting: &str) -> bool {
        self.folder.as_ref().is_some_and(|f| f.join(setting).exists())
    }

    fn remember(&mut self, setting: &str, on: bool) {
        let Some(folder) = &self.folder else { return };
        let file = folder.join(setting);
        let done = if on { std::fs::create_dir_all(folder).and_then(|()| std::fs::write(&file, "")) } else { std::fs::remove_file(&file) };
        if let Err(e) = done
            && e.kind() != std::io::ErrorKind::NotFound
        {
            self.say(format!("This won't be remembered: {e}"));
        }
    }

    fn hold_next(&mut self) {
        self.hands.armed = !self.hands.armed;
    }
}

fn file_name(path: &Path) -> String {
    path.file_name().map_or_else(|| path.display().to_string(), |n| n.to_string_lossy().into_owned())
}

fn poll(app: &mut App, _: f64, tx: &mut Tx) -> bool {
    let mut changed = false;
    if let Some((_, at)) = &app.message {
        if at.elapsed() > Duration::from_secs(8) {
            app.message = None;
            changed = true;
        } else {
            tx.wake_after(Duration::from_millis(500));
        }
    }
    if !app.focused.get() && (app.hands.fleeting() || app.pad_down) {
        app.let_go();
        changed = true;
    }
    if app.player.as_ref().is_some_and(|p| p.done()) {
        app.player = None;
        changed = true;
    } else if app.player.is_some() {
        tx.wake_after(Duration::from_millis(100));
    }
    changed |= app.moves.pass();
    if app.moves.fading() {
        tx.wake_after(Duration::from_millis(16));
    }
    changed |= app.check_input();
    changed |= app.check_from_mac();
    if app.opening.is_some() || app.opening_from_mac.is_some() {
        tx.wake_after(Duration::from_millis(100));
    }
    changed |= app.check_saving();
    if app.saving.is_some() {
        tx.wake_after(Duration::from_millis(100));
    }
    changed |= app.check_take();
    changed |= app.check_sound();
    changed |= app.check_news();
    if let Some(run) = &app.run {
        let paused = app.frame.paused;
        let frame = run.engine.frame();
        // Time alone is no reason to draw unless something shows it.
        let same = Frame { ms: frame.ms, speed: frame.speed, paused, ..app.frame.clone() } == Frame { paused, ..frame.clone() };
        let second = frame.ms / 250 != app.frame.ms / 250;
        if !same || second {
            app.frame = Frame { paused, ..frame };
            if app.inspecting {
                app.details = run.engine.details();
            }
            changed = true;
        }
    }
    changed |= app.warn_mix_only();
    let menu = app.menu_state();
    if app.menu.as_ref() != Some(&menu) {
        if let Some(handle) = app.handle.get() {
            let _ = handle.set_menu(menus(menu.clone()));
            app.menu = Some(menu);
        }
    }
    changed
}

fn key_down(app: &mut App, event: &KeyEvent, tx: &mut Tx) -> bool {
    if app.form_open && event.key == Key::Escape {
        app.toggle_form();
        return true;
    }
    // The panel's keys do nothing while the form covers it.
    if app.choosing() || event.mods.cmd || event.mods.ctrl {
        return false;
    }
    let alt = event.mods.alt;
    match event.key {
        Key::Up | Key::Down | Key::Left | Key::Right if alt => {
            if let Some(key) = panel::beside(tx.focused(), &event.key) {
                tx.focus(key, true);
            }
        }
        Key::Up => app.turn(0, 1),
        Key::Down => app.turn(0, -1),
        Key::Right => app.turn(1, 1),
        Key::Left => app.turn(1, -1),
        // First what is held, then the knob that has the arrows.
        Key::Escape if app.hands.armed || !app.hands.latches().is_empty() => app.drop_latches(),
        Key::Escape => tx.blur(),
        _ => {
            let Some(key) = keys::id_of(event, tx.key_base()) else { return false };
            let Some(id) = keys::control(key, alt) else { return false };
            if !tx.key_repeat() {
                app.grab(By::Key(key), id);
            }
        }
    }
    true
}

fn key_up(app: &mut App, event: &KeyEvent, tx: &mut Tx) -> bool {
    if let Some(key) = keys::id_of(event, tx.key_base()) {
        app.drop_by(By::Key(key));
    }
    false
}

fn modifiers(app: &mut App, mods: Mods, _: &mut Tx) {
    app.modifiers_are(mods.shift, mods.cmd);
}

fn open_dialog(tx: &mut Tx) {
    let options = FileDialogOptions { title: "Open".into(), filters: vec![("Binary images".into(), vec!["bin".into(), keeper::EXTENSION.into()])], ..Default::default() };
    tx.open_files(options, |s: &mut App, answer, _| {
        if let Some(paths) = s.picked(answer) {
            s.take_files(&paths);
        }
    });
}

fn save_dialog(tx: &mut Tx) {
    let options = FileDialogOptions {
        title: "Save Recording".into(),
        file_name: Some("TR-8S Recording.wav".into()),
        filters: vec![("WAV audio".into(), vec!["wav".into()])],
        ..Default::default()
    };
    tx.save_file(options, |s: &mut App, answer, _| {
        if let (Some(path), Some(take)) = (s.picked(answer), &s.take) {
            if let Err(e) = sound::save(take, &path) {
                s.say(format!("Couldn't save {}: {e}", file_name(&path)));
            }
        }
    });
}

fn card_dialog(tx: &mut Tx) {
    let options = FileDialogOptions { title: "Insert SD Card Image".into(), filters: vec![("Disk images".into(), vec!["img".into(), "bin".into(), "dd".into()])], ..Default::default() };
    tx.open_file(options, |s: &mut App, answer, _| {
        if let Some(path) = s.picked(answer) {
            s.insert_card(&path.to_string_lossy());
        }
    });
}

fn ext_in_dialog(tx: &mut Tx) {
    let options = FileDialogOptions { title: "Play Into EXT IN".into(), filters: vec![("WAV audio".into(), vec!["wav".into()])], ..Default::default() };
    tx.open_file(options, |s: &mut App, answer, _| {
        if let Some(path) = s.picked(answer) {
            s.plug_file(&path);
        }
    });
}

fn save_card_dialog(tx: &mut Tx) {
    let options = FileDialogOptions {
        title: "Save SD Card".into(),
        file_name: Some("TR-8S Card.img".into()),
        filters: vec![("Disk images".into(), vec!["img".into()])],
        ..Default::default()
    };
    tx.save_file(options, |s: &mut App, answer, _| {
        if let Some(path) = s.picked(answer) {
            s.save_card(path);
        }
    });
}

fn dump_dialog(tx: &mut Tx) {
    let options = FileDialogOptions {
        title: "Save Memory Dump".into(),
        file_name: Some("TR-8S Memory.bin".into()),
        filters: vec![("Binary images".into(), vec!["bin".into()])],
        ..Default::default()
    };
    tx.save_file(options, |s: &mut App, answer, _| {
        if let Some(path) = s.picked(answer) {
            s.save_dump(path);
        }
    });
}

fn report_dialog(tx: &mut Tx) {
    let options = FileDialogOptions {
        title: "Save Problem Report".into(),
        file_name: Some("TR-8S Problem Report.txt".into()),
        filters: vec![("Text files".into(), vec!["txt".into()])],
        ..Default::default()
    };
    tx.save_file(options, |s: &mut App, answer, _| {
        if let Some(path) = s.picked(answer) {
            s.save_report(&path);
        }
    });
}

/// What the menu bar's items depend on.
#[derive(Clone, Default, PartialEq)]
struct Menu {
    recent: Arc<Vec<Recent>>,
    full_screen: bool,
    running: bool,
    paused: bool,
    inspecting: bool,
    sound: bool,
    usb: bool,
    plugged: bool,
    opening: bool,
    recording: bool,
    recorded: bool,
    playing: bool,
    card: bool,
    /// Whether the memory differs from the original.
    kept: bool,
    unsaved: bool,
    saving: bool,
    labels: bool,
    moves: bool,
    armed: bool,
    latched: bool,
}

fn menus(state: Menu) -> Vec<MenuItem<App>> {
    let Menu { running, paused, inspecting, .. } = state;
    let recent = state.recent.iter().zip(recent::titles(&state.recent)).enumerate().map(|(n, (file, title))| {
        let file = file.clone();
        MenuItem::with_action(title, move |s: &mut App, _: &mut Tx| s.open_recent(&file)).id(format!("recent-{n}"))
    });
    let clear = [MenuItem::separator(), MenuItem::new("Clear Menu", |s: &mut App, _| s.clear_recent()).id("clear-recent")];
    let recent: Vec<_> = recent.chain(clear).collect();
    let key = |s: &str| s.parse().expect("shortcut");
    let mode = |title: &'static str, id: u8, shortcut: &str| {
        let item = MenuItem::with_action(title, move |s: &mut App, _: &mut Tx| {
            s.press(id);
            s.release(id);
        });
        item.id(format!("panel-{id}")).menu("Panel").enabled(running).key_equivalent(key(shortcut))
    };
    vec![
        // Without a menu's name it goes in the app's own.
        MenuItem::about("About TR-8S Emulator", |s: &mut App, _| s.about()).id("about"),
        MenuItem::new("Settings…", |s: &mut App, tx| s.open_settings(tx)).id("settings").key_equivalent(key("cmd+,")),
        MenuItem::new("Open…", |_: &mut App, tx| open_dialog(tx)).id("open").menu("File").key_equivalent(key("cmd+o")),
        MenuItem::submenu("Open Recent", recent).id("recent").menu("File").enabled(!state.recent.is_empty()),
        MenuItem::new("Firmware, Kits and Samples…", |s: &mut App, _| s.toggle_form()).id("files").menu("File").enabled(running).key_equivalent(key("cmd+shift+o")),
        MenuItem::new("Save Recording…", |_: &mut App, tx| save_dialog(tx)).id("save-recording").menu("File").enabled(state.recorded).key_equivalent(key("cmd+s")),
        MenuItem::new("Save SD Card…", |_: &mut App, tx| save_card_dialog(tx)).id("save-card").menu("File").enabled(state.card && !state.saving),
        MenuItem::new("Save Memory Dump…", |_: &mut App, tx| dump_dialog(tx)).id("save-dump").menu("File").enabled(running),
        MenuItem::new("Close Firmware", |s: &mut App, _| s.close_firmware()).id("close-firmware").menu("File").enabled(running),
        mode("TR-REC", front::TR_REC, "cmd+1"),
        mode("Pattern Select", front::PTN_SELECT, "cmd+2"),
        mode("Kit", front::KIT, "cmd+3"),
        mode("Inst", front::INST, "cmd+4"),
        mode("Sample", front::SAMPLE, "cmd+5"),
        mode("Ctrl Select", front::CTRL_SELECT, "cmd+6"),
        mode("Utility", front::UTILITY, "cmd+7"),
        mode("Mute", front::MUTE, "cmd+8"),
        MenuItem::new(if state.armed { "Don't Hold Next Button" } else { "Hold Next Button" }, |s: &mut App, _| s.hold_next())
            .id("hold")
            .menu("Panel")
            .enabled(running)
            .key_equivalent(key("cmd+l")),
        MenuItem::new("Let Go of Held Buttons", |s: &mut App, _| s.drop_latches()).id("let-go").menu("Panel").enabled(state.latched),
        MenuItem::new(if paused { "Resume" } else { "Pause" }, |s: &mut App, _| s.toggle_pause())
            .id("pause")
            .menu("Device")
            .enabled(running)
            .key_equivalent(key("cmd+p")),
        MenuItem::new("Restart", |s: &mut App, _| s.restart()).id("restart").menu("Device").enabled(running).key_equivalent(key("cmd+r")),
        MenuItem::new("Restart With Original Memory", |s: &mut App, _| s.restart_original()).id("original").menu("Device").enabled(running && state.kept),
        MenuItem::separator().id("device-1").menu("Device"),
        MenuItem::new(if state.sound { "Turn Sound Off" } else { "Turn Sound On" }, |s: &mut App, _| s.toggle_sound())
            .id("sound")
            .menu("Device")
            .enabled(running)
            .key_equivalent(key("cmd+shift+m")),
        MenuItem::new(if state.usb { "Disconnect USB" } else { "Connect USB" }, |s: &mut App, _| s.toggle_usb())
            .id("usb")
            .menu("Device")
            .enabled(running)
            .key_equivalent(key("cmd+u")),
        MenuItem::separator().id("device-2").menu("Device"),
        MenuItem::new("Play WAV File Into EXT IN…", |_: &mut App, tx| ext_in_dialog(tx)).id("ext-in-file").menu("Device").enabled(running),
        MenuItem::new("Use Mac Sound Input for EXT IN", |s: &mut App, _| s.listen()).id("ext-in-live").menu("Device").enabled(running && !state.opening),
        MenuItem::new("Unplug EXT IN", |s: &mut App, _| s.plug(None)).id("ext-in-out").menu("Device").enabled(state.plugged),
        MenuItem::separator().id("device-3").menu("Device"),
        MenuItem::new("Insert SD Card Image…", |_: &mut App, tx| card_dialog(tx)).id("insert-card").menu("Device").enabled(!state.card),
        MenuItem::new("Insert Blank SD Card", |s: &mut App, _| s.insert_card(&format!("blank:{BLANK_CARD}"))).id("blank-card").menu("Device").enabled(!state.card),
        MenuItem::new(if state.unsaved { "Eject SD Card Without Saving" } else { "Eject SD Card" }, |s: &mut App, _| s.eject_card())
            .id("eject-card")
            .menu("Device")
            .enabled(state.card && !state.saving),
        MenuItem::separator().id("device-4").menu("Device"),
        MenuItem::new(if state.recording { "Stop Recording" } else { "Record Sound" }, |s: &mut App, _| s.toggle_recording())
            .id("record")
            .menu("Device")
            .enabled(running)
            .key_equivalent(key("cmd+shift+r")),
        MenuItem::new(if state.playing { "Stop Playback" } else { "Play Recording" }, |s: &mut App, _| s.toggle_playback())
            .id("play-recording")
            .menu("Device")
            .enabled(state.recorded && !state.recording)
            .key_equivalent(key("cmd+shift+p")),
        MenuItem::new(if state.labels { "Hide Keys" } else { "Show Keys" }, |s: &mut App, _| s.toggle_labels())
            .id("keys")
            .menu("View")
            .enabled(running)
            .key_equivalent(key("cmd+k")),
        MenuItem::new(if state.moves { "Hide Moves" } else { "Show Moves" }, |s: &mut App, _| s.toggle_moves())
            .id("moves")
            .menu("View")
            .enabled(running)
            .key_equivalent(key("cmd+shift+k")),
        MenuItem::new(if inspecting { "Hide Inspector" } else { "Show Inspector" }, |s: &mut App, tx| s.toggle_inspector(tx))
            .id("inspector")
            .menu("View")
            .enabled(running)
            .key_equivalent(key("cmd+alt+i")),
        MenuItem::new(if state.full_screen { "Exit Full Screen" } else { "Enter Full Screen" }, |_: &mut App, tx| tx.toggle_full_screen())
            .id("full-screen")
            .menu("View")
            .key_equivalent(key("ctrl+cmd+f")),
        // Also in View, which has the shortcut. Help is where people look for it.
        MenuItem::new(if state.labels { "Hide Keys on the Panel" } else { "Show Keys on the Panel" }, |s: &mut App, _| s.toggle_labels())
            .id("help-keys")
            .menu("Help")
            .enabled(running),
        MenuItem::new("Button Combinations", |s: &mut App, tx| s.read_guide(COMBINATIONS, tx)).id("help-combinations").menu("Help"),
        MenuItem::new("Emulator Guide", |s: &mut App, tx| s.read_guide(GUIDE, tx)).id("help-guide").menu("Help"),
        MenuItem::new("Using a Music Program", |s: &mut App, tx| s.read_guide(MUSIC_PROGRAMS, tx)).id("help-music-programs").menu("Help"),
        MenuItem::new("Letting Agents Use the Emulator", |s: &mut App, tx| s.read_guide(AGENTS, tx)).id("help-agents").menu("Help"),
        MenuItem::new("The App's Window and Settings", |s: &mut App, tx| s.read_guide(WINDOW, tx)).id("help-app").menu("Help"),
        MenuItem::new("Known Issues", |s: &mut App, tx| s.read_guide(KNOWN_ISSUES, tx)).id("help-issues").menu("Help"),
        MenuItem::new("Roland's TR-8S Reference Manual (PDF)", |s: &mut App, tx| {
            if let Err(e) = tx.open_url(MANUAL) {
                s.say(format!("Can't open the manual: {e}"));
            }
        })
        .id("help-manual")
        .menu("Help"),
        // Also after the firmware has stopped or was closed.
        MenuItem::new("Save Problem Report…", |_: &mut App, tx| report_dialog(tx)).id("help-report").menu("Help"),
        MenuItem::new("Licences and Notices", |s: &mut App, tx| s.read_notices(tx)).id("help-notices").menu("Help"),
    ]
}

/// The guides, from this crate's folder.
const COMBINATIONS: &str = "../docs/key-combinations.md";
const GUIDE: &str = "../README.md";
const MUSIC_PROGRAMS: &str = "../docs/usb-sound.md";
pub const AGENTS: &str = "../docs/agents.md";
const WINDOW: &str = "README.md";
const LICENCE: &str = "../LICENSE";
const KNOWN_ISSUES: &str = "../docs/known-issues.md";
/// For v3.00, on Roland's site.
const MANUAL: &str = "https://static.roland.com/assets/media/pdf/TR-8S_Reference_eng05_W.pdf";

/// Where a guide is: in the source this was built from, as the app is run from there.
fn guide(path: &str) -> std::io::Result<PathBuf> {
    Path::new(env!("CARGO_MANIFEST_DIR")).join(path).canonicalize()
}

fn c(s: &str) -> Color {
    rune::hex(s).expect("colour literal")
}

fn toolbar(app: &App, ui: Ui, cx: &Cx<App>) -> El {
    // Room for the window's buttons, which full screen hides.
    let leading = if cx.is_full_screen() { 20.0 } else { cx.chrome_insets().leading.max(80.0) + 8.0 };
    let mut bar = row().key("toolbar").w_full().h(TOOLBAR).center_y().gap(4.0).pl(leading).pr(12.0).fill(ui.chrome).window_drag();
    let Some(run) = &app.run else { return bar.child(t("TR-8S", STRONG, ui.ink)).child(notice(app, ui)) };
    let paused = app.frame.paused;
    let state = match &app.frame.fault {
        Some(_) => "Stopped".to_string(),
        None if paused => "Paused".into(),
        None if app.frame.recording.is_some() => {
            let slow = if app.frame.speed > 0.0 && app.frame.speed < 0.9 { format!(", at {:.0}% speed", app.frame.speed * 100.0) } else { String::new() };
            format!("Recording {:.1} s{slow}", app.frame.recording.unwrap() as f64 / 1000.0)
        }
        // Say so only when it matters: at full speed there is nothing to add.
        None if app.frame.speed > 0.0 && app.frame.speed < 0.9 => format!("Running at {:.0}% speed", app.frame.speed * 100.0),
        None if !app.sound => "Running, sound off".into(),
        None => match app.frame.quality {
            Some(q) if q < 0.95 => format!("Running, sound at {:.0}% quality", q * 100.0),
            _ if app.usb_sound && app.also => "Running, sound to USB and this Mac".into(),
            _ if app.usb_sound => "Running, sound to USB".into(),
            _ => "Running".into(),
        },
    };
    bar = bar
        .child(col().child(t(if run.media.known { "TR-8S v3.00" } else if run.media.usbdiag { "usbdiag" } else { "TR-8S" }, STRONG, ui.ink)).child(t(state, SMALL, ui.dim)).help(run.name.clone()))
        .child(notice(app, ui));
    let latches = app.hands.latches();
    if app.hands.armed || !latches.is_empty() {
        let text = if app.hands.armed { "Press the button to hold".into() } else { format!("Holding {}  ✕", latches.iter().map(|&id| front::button_name(id)).collect::<Vec<_>>().join(" + ")) };
        bar = bar.child(
            el().key("let-go")
                .role("button")
                .label(text.clone())
                .help("Let go (Esc)")
                .focusable(true)
                .h(26.0)
                .px(12.0)
                .center()
                .radius(13.0)
                .fill(c("#ffc83d"))
                .on_press(|s: &mut App| s.drop_latches())
                .child(t(text, STRONG, c("#1c1d20")).a11y_hidden()),
        );
    }
    bar = bar
        .child(icon_button(ui, "Hold", "Hold the next button you press down (⌘L). Right-clicking a button does it too.", Glyph::Lock, app.hands.armed, |s: &mut App, _| s.hold_next()))
        .child(icon_button(ui, "Keys", if app.labels { "Hide keys (⌘K)" } else { "Show the key for every control (⌘K)" }, Glyph::Keyboard, app.labels, |s: &mut App, _| s.toggle_labels()));
    let recording = app.frame.recording.is_some();
    bar = bar.child(icon_button(
        ui,
        if recording { "Stop recording" } else { "Record sound" },
        if recording { "Stop recording (⇧⌘R)" } else { "Record what you hear (⇧⌘R)" },
        Glyph::Record,
        recording,
        |s: &mut App, _| s.toggle_recording(),
    ));
    let help = if app.sound { "Turn sound off (⇧⌘M)" } else { "Turn sound on (⇧⌘M)" };
    bar = bar.child(icon_button(ui, "Sound", help, Glyph::Speaker, app.sound, |s: &mut App, _| s.toggle_sound()));
    bar = bar
        .child(icon_button(ui, if paused { "Resume" } else { "Pause" }, if paused { "Resume (⌘P)" } else { "Pause (⌘P)" }, if paused { Glyph::Play } else { Glyph::Pause }, paused, |s: &mut App, _| s.toggle_pause()))
        .child(icon_button(ui, "Restart", "Restart (⌘R)", Glyph::Restart, false, |s: &mut App, _| s.restart()))
        .child(icon_button(ui, "Files", "Firmware, kits and samples (⇧⌘O)", Glyph::Folder, app.form_open, |s: &mut App, _| s.toggle_form()))
        .child(icon_button(ui, "Inspector", "Inspector (⌥⌘I)", Glyph::Sidebar, app.inspecting, |s: &mut App, tx| s.toggle_inspector(tx)));
    bar
}

/// What the app has to say, in the free part of the title bar. A long message takes two lines, and its help
/// has all of one that still doesn't fit.
fn notice(app: &App, ui: Ui) -> El {
    let room = row().grow(1.0).flex_basis(0.0).min_w(0.0).h_full().px(16.0).center();
    let fault = app.frame.fault.as_ref().filter(|_| app.run.is_some());
    let Some(message) = fault.or(app.message.as_ref().map(|m| &m.0)) else { return room };
    let mark = el().size(6.0, 6.0).radius(3.0).fill(if fault.is_some() { c("#ff4438") } else { ui.accent });
    let words = rune::text(message.clone()).font(SMALL).color(ui.ink).wrap().max_lines(2).min_w(0.0).shrink();
    room.child(
        row().key("notice").role("status").label(message.clone()).help(message.clone()).min_w(0.0).shrink().min_h(28.0).px(12.0).py(4.0).gap(9.0).center_y().radius(8.0).fill(ui.well).child(mark).child(words.a11y_hidden()),
    )
}

fn view(app: &App, cx: &mut Cx<App>) -> El {
    app.focused.set(cx.window_focused());
    app.full_screen.set(cx.is_full_screen());
    app.size.set((cx.window_width(), cx.window_height()));
    // Clicking a control must not move Space away from START / STOP.
    cx.keyboard_focus_only();
    let ui = Ui::new(app.dark(cx.system_dark()));
    let height = cx.window_height() - TOOLBAR - 1.0;
    let body = if !app.choosing() {
        let side = if app.inspecting { inspector::WIDTH + 1.0 } else { 0.0 };
        let height = height - panel::hint_height(app);
        // In a window too narrow for both, the inspector covers the panel's end.
        let panel = panel::view(app, &app.frame, ui, (cx.window_width() - side).max(panel::MIN.0), height);
        let mut body = el().w_full().h(height).child(panel);
        if app.inspecting {
            let inspector = inspector::view(app, &app.frame, &app.details, ui, height);
            body = body.child(row().absolute(cx.window_width() - side, 0.0).child(vrule(ui)).child(inspector));
        }
        if app.labels {
            body = col().w_full().child(body).child(panel::hint(app, ui));
        }
        body
    } else {
        files::view(app, ui, height)
    };
    col()
        .w_full()
        .h_full()
        .fill(ui.well)
        .on_drop_files(|s: &mut App, files, _| s.take_files(files))
        .child(toolbar(app, ui, cx))
        .child(hrule(ui))
        .child(body)
}

// ---- Pictures --------------------------------------------------------------------------------

/// Replace the live run with one driven to a known moment, so pictures are repeatable.
fn still(app: &mut App, script: &[(u64, &[Command])], end: u64) {
    let Some(run) = &mut app.run else { return };
    let mut r = Runner::new(&run.media);
    for (at, commands) in script {
        r.run_until(*at);
        for c in *commands {
            r.apply(match *c {
                Command::Button(id, down) => Command::Button(id, down),
                Command::Value(id, v) => {
                    app.values[id as usize] = v;
                    Command::Value(id, v)
                }
                Command::Encoder(n, by) => Command::Encoder(n, by),
                Command::Pad(f) => Command::Pad(f),
                Command::Midi(at, ref bytes) => Command::Midi(at, bytes.clone()),
                Command::Card(ref slot) => Command::Card(slot.clone()),
                Command::Pause(p) => Command::Pause(p),
                Command::ExtIn(ref plug) => Command::ExtIn(plug.clone()),
                Command::Dump(ref path) => Command::Dump(path.clone()),
                Command::Quit => Command::Quit,
                Command::Look { ref space, at, length, ref reply } => Command::Look { space: space.clone(), at, length, reply: reply.clone() },
                Command::Poke { at, ref bytes, ref reply } => Command::Poke { at, bytes: bytes.clone(), reply: reply.clone() },
                Command::Usb(on) => Command::Usb(on),
                Command::Record(on) => Command::Record(on),
                Command::Sound(on) => Command::Sound(on),
                Command::Also(on) => Command::Also(on),
                Command::FromMac(ref from) => Command::FromMac(from.clone()),
            });
        }
    }
    r.run_until(end);
    app.frame = r.frame();
    app.details = r.details();
    app.message = None;
    run.still = true;
    run.engine = Box::new(Still(app.frame.clone(), app.details.clone()));
}

const fn tap(id: u8) -> [Command; 2] {
    [Command::Button(id, true), Command::Button(id, false)]
}

type Scene = (&'static str, fn(&mut App));

/// Pictures to render with `--snap FILE --scene NAME`, from the files given on the command line. Debug
/// builds only, and without sound.
const SCENES: &[Scene] = &[
    ("ready", |s| still(s, &[], 5000)),
    ("message", |s| {
        still(s, &[], 5000);
        s.say("An agent is using the emulator. Settings has the switch to stop that.");
    }),
    // The longest there is, with the least room.
    ("message-long", |s| {
        s.latch(front::SHIFT);
        still(s, &[], 5000);
        s.say(MIX_ONLY);
    }),
    ("files", |s| {
        still(s, &[], 5000);
        s.toggle_form();
    }),
    // With `--window settings`.
    ("settings", |s| rune::scene_window(s.settings_window())),
    ("settings-agents", |s| {
        s.open_agents_for_picture();
        rune::scene_window(s.settings_window());
    }),
    ("settings-files", |s| {
        s.settings.tab = settings::Tab::Files;
        rune::scene_window(s.settings_window());
        s.form.samples = Some("sample-flash.bin".into());
    }),
    ("settings-sound", |s| {
        s.settings.tab = settings::Tab::Sound;
        rune::scene_window(s.settings_window());
    }),
    ("start", |s| {
        s.run = None;
        s.form = Default::default();
        s.message = None;
    }),
    ("playing", |s| {
        let levels = [
            Command::Value(front::LANES[0][0], 220),
            Command::Value(front::LANES[1][0], 190),
            Command::Value(front::LANES[2][0], 90),
            Command::Value(front::LANES[6][0], 160),
            Command::Value(front::LANES[7][0], 205),
            Command::Value(front::LANES[0][3], 60),
            Command::Value(front::LANES[7][2], 210),
        ];
        still(s, &[(4000, &levels), (6000, &tap(front::TR_REC)), (6300, &tap(front::START))], 9000)
    }),
    ("keys", |s| {
        s.labels = true;
        still(s, &[(4000, &tap(front::TR_REC)), (4300, &tap(front::START))], 6000)
    }),
    ("moves", |s| {
        still(s, &[(4000, &tap(front::TR_REC)), (4300, &tap(front::START))], 6000);
        s.moves.show(true);
        s.latch(front::SHIFT);
        s.press(front::STEP + 4);
        s.press(front::TRACK + 3);
        s.set_value(front::LANES[1][0], 255);
        s.set_value(front::LANES[4][0], 60);
        s.set_value(front::LANES[2][3], 200);
        s.set_value(front::K_REVERB, 60);
        s.set_value(front::K_SHUFFLE, 90);
        s.turn(0, 4);
    }),
    ("holding", |s| {
        s.labels = true;
        s.latch(front::SHIFT);
        still(s, &[(4000, &[Command::Button(front::SHIFT, true)])], 5000)
    }),
    ("holding-pattern", |s| {
        s.labels = true;
        s.latch(front::PTN_SELECT);
        still(s, &[(4000, &[Command::Button(front::PTN_SELECT, true)])], 5000)
    }),
    ("inspector", |s| {
        s.inspecting = true;
        still(s, &[(5000, &tap(front::START))], 9000)
    }),
    ("midi", |s| {
        s.inspecting = true;
        s.tab = inspector::Tab::Midi;
        still(s, &[(5000, &tap(front::START))], 9000)
    }),
    ("recorded", |s| {
        still(s, &[(5000, &tap(front::START))], 9000);
        s.take = Some(Arc::new(vec![[0.0; 2]; 9600]));
    }),
    ("recording", |s| {
        still(s, &[(5000, &tap(front::START))], 5400);
        s.frame.recording = Some(1200);
        s.frame.speed = 0.42;
        let details = s.details.clone();
        s.run.as_mut().unwrap().engine = Box::new(Still(s.frame.clone(), details));
    }),
    ("kit", |s| still(s, &[(4000, &tap(front::KIT)), (4500, &[Command::Encoder(0, 1)])], 5500)),
    ("colours", |s| {
        // KIT EDIT, 75 parameters on to COLOR, then each fader picks its own colour.
        let shift = [Command::Button(front::SHIFT, true)];
        let kit = tap(front::KIT);
        let close = [Command::Button(front::SHIFT, false)];
        let turn = [Command::Encoder(0, 1)];
        let enter = tap(front::ENTER);
        let sliders: Vec<_> = (0..11).map(|n| Command::Value(front::LANES[n][0], (n * 25) as u8)).collect();
        let mut script: Vec<(u64, &[Command])> = vec![(4000, &shift), (4100, &kit), (4400, &close)];
        script.extend((0..75).map(|n| (4600 + 60 * n, &turn[..])));
        script.extend([(9300, &enter[..]), (9700, &sliders[..])]);
        still(s, &script, 10500)
    }),
];

/// The version in Cargo.toml. The Makefile adds which build it is: how many commits there were, and the last.
pub const VERSION: &str = match option_env!("TR8S_VERSION") {
    Some(version) => version,
    None => concat!(env!("CARGO_PKG_VERSION"), " (development build)"),
};

const USAGE: &str = "usage: tr8s-app [FIRMWARE.bin] [--flash BOOT_FLASH_DUMP.bin] [--nor SAMPLE_FLASH_DUMP.bin] [--sd CARD.img|blank:MB] [--ext-in SOUND.wav] [--no-save] [--usb] [--agents]\n       tr8s-app --mcp\n       tr8s-app --version\n\nKits, patterns and settings you store with WRITE are kept in ~/Library/Application Support/TR-8S Emulator.\n--no-save starts from the files as they are, and keeps nothing.\n--agents lets agents use the app this time, as Settings > General does for good. Their programs start --mcp.";

#[derive(Debug, Default, PartialEq)]
struct Arguments {
    image: Option<PathBuf>,
    flash: Option<PathBuf>,
    nor: Option<PathBuf>,
    card: Option<String>,
    ext_in: Option<PathBuf>,
    no_save: bool,
    /// Whether to start with USB connected.
    usb: bool,
    /// Whether to let agents in, this time.
    agents: bool,
}

/// Rune reads its own options (`--snap`, `--scene`, ...) from the same line, so those are passed over.
fn arguments(args: impl Iterator<Item = String>) -> Arguments {
    let (mut found, mut option) = (Arguments::default(), None);
    for arg in args {
        if arg == "--usb" {
            (found.usb, option) = (true, None);
            continue;
        }
        if arg == "--agents" {
            (found.agents, option) = (true, None);
            continue;
        }
        match option.take().as_deref() {
            Some("--flash") => found.flash = Some(arg.into()),
            Some("--nor") => found.nor = Some(arg.into()),
            Some("--sd") => found.card = Some(arg),
            Some("--ext-in") => found.ext_in = Some(arg.into()),
            _ if arg == "--no-save" => found.no_save = true,
            Some(_) if !arg.starts_with("--") => {}
            _ if arg.starts_with("--") => option = Some(arg),
            _ => found.image = Some(arg.into()),
        }
    }
    found
}

/// The window and everything that hears the keyboard, but for the menus.
fn window(app: App, min_height: f32) -> Window<App> {
    let spec = AppSpec {
        min_size: Some((panel::MIN.0, min_height)),
        poll: Some(poll),
        on_key: Some(key_down),
        scenes: SCENES,
        setup: Some(|s: &mut App, waker| {
            s.waker = Some(waker);
            s.apply_scheme();
            // Runs started before there was a window had nothing to wake.
            if s.run.as_ref().is_some_and(|r| !r.still) {
                s.restart();
            }
            if s.settings.start_agents {
                s.open_agents();
            }
        }),
        ..AppSpec::without_init("TR-8S", (1320.0, 850.0), view)
    };
    Window::new(spec).with_state(app).titlebar(Titlebar::new(TOOLBAR)).on_key_up_capture(key_up).on_modifiers(modifiers).on_quit(|s: &mut App, _: &mut Tx| {
            // Nothing drops the app itself.
            s.agents = None;
            s.close();
        })
        // Otherwise the app would go on for as long as Settings is open.
        .on_close_request(|_: &mut App, tx: &mut Tx| {
            tx.quit();
            CloseResponse::Close
        })
        // From Finder, or dropped on the Dock icon.
        .on_open_files(|s: &mut App, files, _| s.take_files(files))
}

/// `kill`, Ctrl-C and a closed terminal quit like the menu does, so that everything is saved. The second one
/// ends the app at once.
fn quit_on_signals(app: AppHandle<App>) {
    use signal_hook::{consts::{SIGHUP, SIGINT, SIGTERM}, iterator::Signals, low_level::emulate_default_handler};
    // Without this they end the app at once, as they do by default.
    let Ok(mut signals) = Signals::new([SIGHUP, SIGINT, SIGTERM]) else { return };
    std::thread::spawn(move || {
        let mut signals = signals.forever();
        if signals.next().is_some() {
            app.quit();
        }
        if let Some(signal) = signals.next() {
            let _ = emulate_default_handler(signal);
        }
    });
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    if std::env::args().any(|a| a == "--help" || a == "-h") {
        println!("{USAGE}");
        return Ok(());
    }
    if std::env::args().nth(1).is_some_and(|a| a == "--version" || a == "-V") {
        println!("tr8s-app {VERSION}");
        return Ok(());
    }
    if std::env::args().nth(1).is_some_and(|a| a == "--mcp") {
        return Ok(agents::bridge::run()?);
    }
    let picture = std::env::args().any(|a| a == "--snap");
    // Rune leaves this out of release builds, which would open a window and play aloud instead.
    if picture && !cfg!(debug_assertions) {
        return Err("--snap needs a debug build: leave out --release".into());
    }
    if std::env::args().any(|arg| arg == "--lab") {
        return Err("Build tr8s-app with --features lab to use --lab".into());
    }
    let args = std::env::args().skip(1);
    let arguments = arguments(args);
    let read = |p: &PathBuf| std::fs::read(p).map(Arc::new).map_err(|e| format!("{}: {e}", p.display()));
    let mut app = App::new();
    app.flash = arguments.flash.as_ref().map(read).transpose()?;
    app.nor = arguments.nor.as_ref().map(read).transpose()?;
    app.originals.extend(arguments.flash.iter().chain(&arguments.nor).cloned());
    let given = arguments.flash.is_some() || arguments.nor.is_some();
    app.files = recent::Files { firmware: None, flash: arguments.flash.clone(), samples: arguments.nor.clone() };
    // Pictures show the files as they are, too.
    if !arguments.no_save && !std::env::args().any(|a| a == "--snap") {
        app.folder = keeper::folder();
    }
    app.read_settings();
    app.settings.start_agents |= arguments.agents;
    if picture {
        (app.sound, app.labels, app.settings.start_agents) = (false, false, false);
    }
    if app.flash.as_ref().is_some_and(|f| f.len() != FLASH_SIZE) {
        return Err(format!("--flash: a boot flash dump is {FLASH_SIZE} bytes").into());
    }
    if let Some(name) = arguments.card {
        let card = Card::named(&name).map_err(|e| format!("--sd {name}: {e}"))?.share();
        app.slot = Some(Slot { name, card });
    }
    if let Some(path) = arguments.ext_in {
        app.plug = Some(Plug::file(&path).map_err(|e| format!("--ext-in {}: {e}", path.display()))?);
    }
    app.usb |= arguments.usb;
    let image = arguments.image;
    app.read_recent();
    // With room for the keys' hints, as they can be turned on at any size.
    let min_height = panel::MIN.1 + panel::HINT + TOOLBAR + 1.0;
    if let Some(image) = image {
        app.open(&[image]);
    } else if !given {
        app.open_last();
    }
    if app.run.is_none() && app.form == recent::Files::default() {
        app.form = app.files.clone();
    }
    let handle = app.handle.clone();
    let window = window(app, min_height);
    quit_on_signals(window.handle());
    let _ = handle.set(window.handle());
    menus(Menu::default()).into_iter().fold(window, |w, item| w.menu_item(item)).run();
    Ok(())
}

#[cfg(test)]
pub mod tests {
    use super::*;

    /// A file of your own. None is in the repository, so tests that need one look in `files/`.
    pub fn local(name: &str) -> Option<PathBuf> {
        let found = Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().map(|d| d.join("files").join(name)).find(|p| p.exists());
        if found.is_none() {
            eprintln!("SKIPPED: files/{name} not found");
        }
        found
    }

    pub fn image() -> Option<PathBuf> {
        local("firmware.bin")
    }

    fn wait(app: &mut App, what: impl Fn(&Frame) -> bool) -> bool {
        let start = Instant::now();
        while start.elapsed() < Duration::from_secs(15) {
            app.frame = app.run.as_ref().unwrap().engine.frame();
            if what(&app.frame) {
                return true;
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        false
    }

    #[test]
    fn a_file_that_is_not_firmware_leaves_the_app_as_it_was() {
        let mut app = App::new();
        app.open(&["/dev/null".into()]);
        assert!(app.run.is_none());
        assert!(app.message.unwrap().0.contains("isn't a TR-8S main image"));
    }

    #[test]
    fn the_guides_are_where_help_looks() {
        for path in [COMBINATIONS, GUIDE, MUSIC_PROGRAMS, AGENTS, WINDOW, KNOWN_ISSUES, LICENCE] {
            assert!(guide(path).is_ok(), "{path}");
        }
    }

    #[test]
    fn a_dialog_that_cannot_be_shown_says_so() {
        // Only there with Rune's `native-file-dialog` feature: without it no dialog opens.
        let _ = rune::FileDialogs::native();
        let mut app = App::new();
        assert_eq!(app.picked::<PathBuf>(Ok(None)), None);
        assert!(app.message.is_none(), "cancelling isn't an error");
        assert_eq!(app.picked(Ok(Some(PathBuf::from("a.bin")))), Some("a.bin".into()));
        assert_eq!(app.picked::<PathBuf>(Err(rune::FileDialogError("no window".into()))), None);
        assert_eq!(app.message.unwrap().0, "Couldn't show the file dialog: no window");
    }

    #[test]
    fn the_panel_moves_as_one_when_the_inspector_opens_and_closes() {
        let Some(image) = image() else { return };
        let mut app = App::new();
        app.sound = false;
        app.open(&[image]);
        still(&mut app, &[], 100);
        // Wide enough for both, so the window keeps its size.
        let mut rt = window(app, 703.0).headless_runtime((1500.0, 850.0), rune::Env::new(true, 1.0));
        rt.frame(0.0);
        let places = |rt: &rune::Runtime<App>| rt.elements().into_iter().filter(|e| e.path.contains("panel/")).map(|e| (e.path, e.rect)).collect::<Vec<_>>();
        for _ in 0..2 {
            let before = places(&rt);
            rt.click("Inspector");
            rt.frame(1.0 / 60.0);
            let first = places(&rt);
            for _ in 0..90 {
                rt.frame(1.0 / 60.0);
            }
            assert!(before.len() > 50 && first != before);
            assert_eq!(first, places(&rt), "something was still on its way");
        }
    }

    /// As usbdiag's own host tool does it, through the ports other programs see.
    #[test]
    fn usbdiag_opens_from_its_update_and_answers_other_programs() {
        let Some(update) = local("usbdiag.bin") else { return };
        let media = Media::firmware(std::fs::read(update).unwrap()).unwrap();
        assert!(media.usbdiag && !media.known);
        let mut r = Runner::new(&media);
        r.open_usb_ports();
        r.apply(Command::Usb(true));
        r.run_until(800);
        let details = r.details();
        assert_eq!((details.usb.as_str(), &details.usb_ports[..]), ("libre-tr8s usbdiag 0.6", &["usbdiag 0.6 (emulator)".to_string()][..]));

        // Found by its number, as an emulator may be running with a port of the same name.
        let (from, to) = r.usb_port_ids()[0];
        let client = coremidi::Client::new("TR-8S test").unwrap();
        let (tx, rx) = channel();
        let input = client.input_port("in", move |packets| packets.iter().for_each(|p| drop(tx.send(p.data().to_vec())))).unwrap();
        input.connect_source(&coremidi::Source::from_unique_id(from).unwrap()).unwrap();
        let out = client.output_port("out").unwrap();
        out.send(&coremidi::Destinations.into_iter().find(|d| d.unique_id() == Some(to)).unwrap(), &coremidi::PacketBuffer::new(0, &[0xf0, 0x7d, 0, 0xf7])).unwrap();
        let (start, mut got) = (Instant::now(), vec![]);
        while got.last() != Some(&0xf7) && start.elapsed() < Duration::from_secs(10) {
            r.run_until(r.ms() + 5);
            got.extend(rx.try_iter().flatten());
            std::thread::sleep(Duration::from_millis(1));
        }
        assert_eq!(got, [0xf0, 0x7d, 0, 5, 0, 3, 0xf7]);
        assert_eq!(r.details().usb_received, 4);
        r.apply(Command::Usb(false));
        r.run_until(r.ms() + 50);
        assert_eq!(r.details().usb_ports, ["none"]);
    }

    #[test]
    fn arguments_leave_runes_options_alone() {
        let parse = |line: &str| arguments(line.split(' ').map(String::from));
        let image = Some("a.bin".into());
        assert_eq!(parse("a.bin --snap x.png --scene kit"), Arguments { image: image.clone(), ..Default::default() });
        let all = Arguments { image, flash: Some("f.bin".into()), nor: Some("n.bin".into()), card: Some("c.img".into()), ext_in: Some("e.wav".into()), no_save: true, usb: true, agents: true };
        assert_eq!(parse("--flash f.bin --scale 2 --no-save --agents --usb a.bin --nor n.bin --sd c.img --ext-in e.wav"), all);
    }

    #[test]
    fn a_card_stays_until_ejected_and_saves_to_a_file() {
        let dir = std::env::temp_dir().join(format!("tr8s-app-card-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let (image, copy) = (dir.join("card.IMG"), dir.join("copy.img"));
        std::fs::write(&image, vec![7; 1 << 20]).unwrap();
        let mut app = App::new();
        // As if dropped on the window.
        app.open(std::slice::from_ref(&image));
        let state = app.menu_state();
        assert!(state.card && !state.unsaved, "{:?}", app.message);
        let slot = app.slot.clone().unwrap();
        assert_eq!(slot.about(), "1 MB");
        slot.card.lock().unwrap().write(3, [9; card::BLOCK]);
        assert!(app.menu_state().unsaved);
        app.insert_card("blank:64");
        assert_eq!(app.slot.as_ref().unwrap().about(), "1 MB, 0.5 KB not saved");
        app.save_card(copy.clone());
        let how = app.saving.take().unwrap().recv().unwrap();
        assert_eq!(how, "Saved the card as copy.img.");
        assert!(!app.menu_state().unsaved);
        assert!(std::fs::read(&image).unwrap().iter().all(|&b| b == 7));
        assert_eq!(std::fs::read(&copy).unwrap()[3 * 512], 9);
        app.eject_card();
        app.insert_card("blank:2048");
        assert_eq!(app.slot.as_ref().unwrap().about(), "2 GB");
        std::fs::remove_dir_all(&dir).unwrap();
    }

    /// Presses a button for as long as a person would, and gives the firmware time to answer.
    fn tap(app: &mut App, id: u8) {
        app.press(id);
        app.release(id);
        let from = app.run.as_ref().unwrap().engine.frame().ms;
        assert!(wait(app, |f| f.ms > from + 300), "stands still");
    }

    /// Sets the LCD contrast to 7 from the 5 of the empty memory, and stores that with WRITE.
    fn store_contrast(app: &mut App) {
        assert_eq!(contrast(app), "5");
        tap(app, front::ENTER);
        app.turn(0, 2);
        assert!(wait(app, |f| f.text().ends_with('7')), "{}", app.frame.text());
        tap(app, front::WRITE);
        assert!(wait(app, |f| f.text().contains("System")), "{}", app.frame.text());
        tap(app, front::ENTER);
        assert!(wait(app, |f| f.text().contains("System Write?")), "{}", app.frame.text());
        app.press(front::ENTER);
        app.release(front::ENTER);
        assert!(wait(app, |f| f.text().contains("Completed!")), "{}", app.frame.text());
    }

    /// Waits for the start, and reads the contrast under UTILITY.
    fn contrast(app: &mut App) -> String {
        assert!(wait(app, |f| f.text().contains("PTN_001")), "{}", app.frame.text());
        tap(app, front::UTILITY);
        assert!(wait(app, |f| f.text().contains("LCD Contrast")), "{}", app.frame.text());
        app.frame.text().split(' ').next_back().unwrap().into()
    }

    fn files(dir: &Path, ending: &str) -> Vec<PathBuf> {
        std::fs::read_dir(dir).unwrap().map(|f| f.unwrap().path()).filter(|p| p.to_string_lossy().ends_with(ending)).collect()
    }

    #[test]
    fn what_is_stored_outlasts_the_app_until_the_original_is_asked_for() {
        let Some(image) = image() else { return };
        let dir = std::env::temp_dir().join(format!("tr8s-app-keep-{}", std::process::id()));
        let app = || {
            let mut app = App::new();
            app.sound = false;
            app.folder = Some(dir.clone());
            app.open(std::slice::from_ref(&image));
            app
        };
        let mut first = app();
        store_contrast(&mut first);
        // At once, before anything was saved by itself.
        first.close();
        drop(first);
        assert_eq!(files(&dir, ".tr8smem").len(), 1);

        let mut second = app();
        // Meanwhile another one must leave the file alone, and says so.
        let third = app();
        assert!(third.message.as_ref().unwrap().0.contains("won't be saved"), "{:?}", third.message);
        drop(third);
        assert_eq!(contrast(&mut second), "7");
        assert!(second.frame.kept);
        // All of the memory, as another firmware could start from. Never over a file it started from.
        second.save_dump(image.clone());
        assert!(second.message.as_ref().unwrap().0.contains("Choose another name"));
        let whole = dir.join("whole.bin");
        second.save_dump(whole.clone());
        second.restart_original();
        assert_eq!(std::fs::metadata(&whole).unwrap().len(), FLASH_SIZE as u64);
        assert_eq!(contrast(&mut second), "5");
        assert!(!second.frame.kept);
        let aside = files(&dir, "set aside 1.tr8smem");
        assert_eq!((aside.len(), files(&dir, ".tr8smem").len()), (1, 1));
        second.open(&aside);
        assert!(second.message.as_ref().unwrap().0.contains("Opened the saved memory"), "{:?}", second.message);
        assert_eq!(contrast(&mut second), "7");
        drop(second);

        // A damaged file is kept, and doesn't stop the app.
        let file = files(&dir, "empty.tr8smem").remove(0);
        std::fs::write(&file, "not this").unwrap();
        let mut fourth = app();
        assert!(fourth.message.as_ref().unwrap().0.contains("can't be read"), "{:?}", fourth.message);
        assert_eq!(contrast(&mut fourth), "5");
        assert_eq!(std::fs::read(&files(&dir, "damaged 1.tr8smem")[0]).unwrap(), b"not this");
        drop(fourth);
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn memory_saves_itself_while_the_firmware_runs() {
        let Some(image) = image() else { return };
        let dir = std::env::temp_dir().join(format!("tr8s-app-autosave-{}", std::process::id()));
        let mut app = App::new();
        app.sound = false;
        app.folder = Some(dir.clone());
        app.open(&[image]);
        store_contrast(&mut app);
        let start = Instant::now();
        while files(&dir, ".tr8smem").is_empty() {
            assert!(start.elapsed() < Duration::from_secs(15), "{}", app.run.as_ref().unwrap().engine.details().keeping);
            std::thread::sleep(Duration::from_millis(20));
        }
        // It is whole as soon as it is there.
        assert!(!Memory::read(&std::fs::read(&files(&dir, ".tr8smem")[0]).unwrap()).unwrap().is_empty());
        drop(app);
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn a_wav_file_goes_into_ext_in_and_stays_through_a_restart() {
        let Some(image) = image() else { return };
        let path = std::env::temp_dir().join(format!("tr8s-ext-in-{}.WAV", std::process::id()));
        std::fs::write(&path, tr8s_emu::wav::stereo((0..960).map(|i| [if i % 96 < 48 { 0.5 } else { -0.5 }; 2]))).unwrap();
        let mut app = App::new();
        app.open(&[image]);
        // As if dropped on the window.
        app.open(std::slice::from_ref(&path));
        let ready = |app: &mut App| {
            let start = Instant::now();
            while !app.check_input() {
                assert!(start.elapsed() < Duration::from_secs(5), "nothing got ready");
                std::thread::sleep(Duration::from_millis(5));
            }
        };
        ready(&mut app);
        std::fs::remove_file(&path).unwrap();
        assert!(app.menu_state().plugged, "{:?}", app.message);
        let level = |app: &App, want: std::ops::Range<f32>| {
            let start = Instant::now();
            while !want.contains(&app.run.as_ref().unwrap().engine.details().ext_in) {
                assert!(start.elapsed() < Duration::from_secs(15), "no level in {want:?}");
                std::thread::sleep(Duration::from_millis(5));
            }
        };
        level(&app, 0.49..0.51);
        app.restart();
        level(&app, 0.49..0.51);
        app.plug(None);
        level(&app, 0.0..0.001);
        app.open(&["missing.wav".into()]);
        ready(&mut app);
        assert!(!app.menu_state().plugged && app.message.is_some());
    }

    #[test]
    fn live_input_goes_into_ext_in_until_it_is_lost() {
        let Some(image) = image() else { return };
        let mut app = App::new();
        app.open(&[image]);
        assert!(!app.menu_state().opening && app.plug.is_none(), "nothing listens unasked");
        let (live, feeder) = Listening::synthetic();
        // As if macOS had just given its permission.
        let (tx, rx) = channel();
        app.opening = Some(rx);
        tx.send(Ok(Plug::Live(live))).unwrap();
        assert!(app.check_input() && app.menu_state().plugged);
        let start = Instant::now();
        while app.run.as_ref().unwrap().engine.details().ext_in < 0.4 {
            assert!(start.elapsed() < Duration::from_secs(15), "nothing arrives");
            feeder.push_sine(440.0, 0.5, 960);
            std::thread::sleep(Duration::from_millis(10));
        }
        feeder.disconnect("unplugged");
        assert!(app.check_input() && app.plug.is_none());
        assert!(app.message.as_ref().unwrap().0.contains("unplugged"));
    }

    /// Lets that much of the device's time pass.
    fn pass(app: &mut App, ms: u64) {
        let from = app.run.as_ref().unwrap().engine.frame().ms;
        assert!(wait(app, |f| f.ms > from + ms), "stands still");
    }

    /// Goes to a pattern, both numbered from 0. Holding PTN SELECT asks for the bank.
    fn choose_pattern(app: &mut App, bank: u8, pattern: u8) {
        app.press(front::PTN_SELECT);
        pass(app, 600);
        tap(app, front::STEP + bank);
        app.release(front::PTN_SELECT);
        pass(app, 300);
        tap(app, front::STEP + pattern);
        pass(app, 300);
    }

    /// Everything but the loudspeaker, for a while: `cargo test --release live_sound_keeps -- --nocapture`.
    /// With both dumps it plays their patterns. Without them there are only empty ones, which is far less to do.
    #[test]
    fn live_sound_keeps_up_with_the_clock() {
        let Some(image) = image() else { return };
        let dump = |name: &str| local(name).map(|path| Arc::new(std::fs::read(path).unwrap()));
        let dumps = dump("boot-flash.bin").zip(dump("sample-flash.bin"));
        let mut app = App::new();
        let real = dumps.is_some();
        if let Some((flash, nor)) = dumps {
            (app.flash, app.nor) = (Some(flash), Some(nor));
        } else {
            eprintln!("Without both dumps this is the lighter check, of a sequencer without notes");
        }
        app.open(&[image]);
        if real {
            assert!(wait(&mut app, |f| f.ms > 4700), "only {} ms", app.frame.ms);
            // An ordinary one, and the one that costs the most (`tr8s bench --scan`).
            for (name, bank, pattern) in [("1-01", 0, 0), ("2-12", 1, 11)] {
                choose_pattern(&mut app, bank, pattern);
                keeps_up(&mut app, name, true);
            }
        } else {
            assert!(wait(&mut app, |f| f.text().contains("PTN_001")), "{}", app.frame.text());
            keeps_up(&mut app, "an empty pattern", false);
        }
    }

    /// It makes its sound in the processor cores, so it needs their code translated.
    #[cfg(target_arch = "aarch64")]
    #[test]
    fn the_construct_os_keeps_up_with_the_clock() {
        let Some(update) = local("construct.bin") else { return };
        let mut app = App::new();
        app.open(&[update]);
        assert!(wait(&mut app, |f| f.text().contains("CLUBBED")), "{}", app.frame.text());
        keeps_up(&mut app, "The Construct OS", false);
    }

    /// Plays the chosen pattern for four seconds. If it has `notes`, they must come all the time and be heard.
    fn keeps_up(app: &mut App, name: &str, notes: bool) {
        tap(app, front::START);
        assert!(wait(app, |f| f.leds[27] > 100), "START doesn't light");
        app.toggle_recording();
        println!("{name}: {}", app.frame.text());
        let engine = |app: &App| {
            let engine = &app.run.as_ref().unwrap().engine;
            (engine.frame(), engine.details())
        };
        let (start, from) = (Instant::now(), engine(app));
        let (mut slowest, mut played) = (0, from.1.notes);
        for half in 1..=8 {
            std::thread::sleep(Duration::from_millis(500));
            let (frame, details) = engine(app);
            let late = start.elapsed().as_millis() as i64 - (frame.ms - from.0.ms) as i64;
            slowest = slowest.max(late);
            let (ready, gaps) = details.sound.unwrap();
            println!("late {late} ms, quality {:.2}, {ready:.0} ms kept ready, {} gaps, {} notes", frame.quality.unwrap(), gaps - from.1.sound.unwrap().1, details.notes - from.1.notes);
            if notes && half % 2 == 0 {
                assert!(details.notes > played, "{name} plays no notes in second {}", half / 2);
                played = details.notes;
            }
        }
        app.toggle_recording();
        assert!(wait(app, |f| f.recording.is_none()));
        let take = app.run.as_ref().unwrap().engine.take().expect("a recording");
        let peak = take.iter().flatten().fold(0.0f32, |m, v| m.max(v.abs()));
        println!("{name}: {slowest} ms late at most, peak {peak:.4}");
        tap(app, front::START);
        assert!(!notes || peak > 1e-3, "{name} is silent");
        // Whatever else the Mac is doing, the sequencer must not fall behind.
        assert!(slowest < 300, "{name}: {slowest} ms late");
    }

    /// Changes kits while a pattern plays, with everything but the loudspeaker, and prints how much of the sound was left
    /// out: `cargo test --release kit_changes -- --nocapture`. Only the worst is an error, as the Mac may be busy.
    #[test]
    fn kit_changes_leave_the_sound_whole() {
        let (Some(image), Some(flash), Some(nor)) = (image(), local("boot-flash.bin"), local("sample-flash.bin")) else { return };
        let mut media = Media::firmware(std::fs::read(image).unwrap()).unwrap();
        media.flash = Some(Arc::new(std::fs::read(flash).unwrap()));
        media.nor = Some(Arc::new(std::fs::read(nor).unwrap()));
        let changes = |mut r: Runner| {
            tr8s_emu::urgent();
            // As the engine does it: a step whenever the device wants more.
            let play = |r: &mut Runner, ms: u64| {
                let until = r.ms() + ms;
                while r.ms() < until {
                    if r.wants_sound() { r.sound_step() } else { std::thread::sleep(Duration::from_micros(500)) }
                }
            };
            r.run_until(4700);
            r.apply(Command::Sound(Some(To::Speakers)));
            for button in [front::KIT, front::START] {
                r.apply(Command::Button(button, true));
                r.apply(Command::Button(button, false));
                play(&mut r, 1500);
            }
            let count = |r: &Runner| (r.m.bus.io.dsp.audio.at, r.m.bus.io.dsp.audio.cores[0].t, r.details().sound.unwrap().1);
            let mut left_out = vec![];
            let gaps = count(&r).2;
            for _ in 0..16 {
                let before = count(&r);
                r.apply(Command::Encoder(0, 1));
                play(&mut r, 400);
                let after = count(&r);
                left_out.push(((after.0 - before.0) - (after.1 - before.1)) as f64 / 96.0);
            }
            (left_out, count(&r).2 - gaps)
        };
        let (left_out, gaps) = std::thread::scope(|s| s.spawn(|| changes(Runner::new(&media))).join().unwrap());
        let list = left_out.iter().map(|ms| format!("{ms:.1}")).collect::<Vec<_>>().join(" ");
        println!("milliseconds of sound left out at each change: {list}; {gaps} gaps");
        assert!(left_out.iter().sum::<f64>() < 16.0 * 200.0, "{list}");
    }

    /// The same for USB audio, into a pretended device, or with TR8S_DEVICE=1 the installed one. Prints what
    /// it costs beside the loudspeakers: `cargo test --release usb_sound -- --nocapture`.
    #[test]
    fn usb_sound_plays_into_the_device() {
        let Some(image) = image() else { return };
        let dump = |name: &str| local(name).map(|path| Arc::new(std::fs::read(path).unwrap()));
        let mut media = Media::firmware(std::fs::read(&image).unwrap()).unwrap();
        media.flash = dump("boot-flash.bin");
        media.nor = dump("sample-flash.bin");
        if media.flash.is_none() {
            return;
        }
        let mut r = Runner::new(&media);
        r.run_until(4000);
        r.apply(Command::Button(front::START, true));
        r.apply(Command::Button(front::START, false));
        let steps = |r: &mut Runner, n| {
            let start = Instant::now();
            for _ in 0..n {
                r.sound_step();
            }
            start.elapsed().as_secs_f64() * 1000.0 / n as f64
        };
        for round in 0..3 {
            for (to, also) in [(To::Speakers, false), (To::Usb, false), (To::Usb, true)] {
                r.apply(Command::Also(also));
                r.apply(Command::Usb(to == To::Usb));
                r.apply(Command::Sound(Some(to)));
                r.apply(Command::Record(true));
                steps(&mut r, 1000);
                let load = steps(&mut r, 1000);
                r.apply(Command::Record(false));
                println!("round {round}, {to:?}, here too {also}: {load:.2} ms a millisecond at {:.0}% quality", r.frame().quality.unwrap() * 100.0);
                assert!(r.take.take().unwrap()[96_000..].iter().any(|s| s[0].abs() > 1e-3), "{to:?} is silent");
                let usb = &r.m.bus.io.dsp.audio.usb;
                assert_eq!(usb.to_computer, if to == To::Usb { 14 } else { 0 });
                assert!(usb.received.is_empty(), "kept for nobody");
            }
        }
        r.apply(Command::Usb(false));
        r.apply(Command::Sound(Some(To::Speakers)));
        assert!(r.silent.is_none());
    }

    #[test]
    fn sound_leaves_usb_when_the_cable_is_pulled() {
        let mut app = App::new();
        app.send_sound_to_usb(true);
        assert!(app.usb && app.output() == Some(To::Usb));
        app.toggle_usb();
        assert_eq!(app.output(), Some(To::Speakers));
        app.send_sound_to_usb(true);
        app.toggle_sound();
        assert!(app.output().is_none() && app.usb_sound);
    }

    #[test]
    fn sound_to_usb_is_remembered_until_it_is_turned_off() {
        let dir = std::env::temp_dir().join(format!("tr8s-app-usb-{}", std::process::id()));
        let app = || {
            let mut app = App::new();
            app.folder = Some(dir.clone());
            app
        };
        assert!(!app().remembers(USB_SOUND));
        app().send_sound_to_usb(true);
        let mut second = app();
        assert!(second.remembers(USB_SOUND));
        // Muting is something else.
        (second.usb, second.usb_sound) = (true, true);
        second.toggle_sound();
        assert!(second.remembers(USB_SOUND));
        second.send_sound_to_usb(false);
        assert!(!second.remembers(USB_SOUND));
        // Pulling the cable turns it off too.
        second.send_sound_to_usb(true);
        second.toggle_usb();
        assert!(!second.remembers(USB_SOUND));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    /// A machine that has nothing but trouble with its sound.
    struct Silent(Cell<Option<String>>);

    impl Drive for Silent {
        fn send(&self, _: Command) {}
        fn frame(&self) -> Frame {
            Frame::default()
        }
        fn details(&self) -> Details {
            Details::default()
        }
        fn take(&self) -> Option<Take> {
            None
        }
        fn silent(&self) -> Option<String> {
            self.0.take()
        }
        fn news(&self) -> Option<String> {
            None
        }
    }

    #[test]
    fn a_missing_usb_device_plays_here_and_the_choice_is_kept() {
        let Some(image) = image() else { return };
        let dir = std::env::temp_dir().join(format!("tr8s-app-no-usb-{}", std::process::id()));
        let mut app = App::new();
        app.folder = Some(dir.clone());
        app.remember(USB_SOUND, true);
        (app.usb, app.usb_sound) = (true, true);
        let media = Media::firmware(std::fs::read(image).unwrap()).unwrap();
        app.run = Some(Run { engine: Box::new(Silent(Cell::new(Some("not installed".into())))), media, name: String::new(), still: false });
        app.frame.mix_only = true;
        assert!(app.check_sound() && !app.warn_mix_only());
        assert_eq!(app.output(), Some(To::Speakers));
        assert!(app.message.as_ref().unwrap().0.contains("not installed"), "{:?}", app.message);
        assert!(app.remembers(USB_SOUND));
        // What the drums lack waits for that message to go, and is told until someone sees it, once.
        assert!(!app.told_mix_only);
        app.focused.set(false);
        for seen in [false, false, true] {
            app.focused.set(seen);
            app.message = None;
            app.warn_mix_only();
            assert_eq!(app.message.as_ref().unwrap().0, MIX_ONLY);
            assert_eq!(app.told_mix_only, seen);
        }
        app.message = None;
        assert!(!app.warn_mix_only());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn drums_that_are_only_in_the_mix_are_noticed() {
        let Some(image) = image() else { return };
        let dump = |name: &str| local(name).map(|path| Arc::new(std::fs::read(path).unwrap()));
        let mut media = Media::firmware(std::fs::read(&image).unwrap()).unwrap();
        (media.flash, media.nor) = (dump("boot-flash.bin"), dump("sample-flash.bin"));
        if media.flash.is_none() || media.nor.is_none() {
            return;
        }
        let mut r = Runner::new(&media);
        r.apply(Command::Usb(true));
        r.apply(Command::Sound(Some(To::Usb)));
        let run = |r: &mut Runner, ms| (0..ms).for_each(|_| r.sound_step());
        let press = |r: &mut Runner, id| {
            r.apply(Command::Button(id, true));
            r.apply(Command::Button(id, false));
            run(r, 300);
        };
        run(&mut r, 6000);
        assert!(!r.frame().mix_only, "nothing plays yet");
        press(&mut r, front::START);
        run(&mut r, 5000);
        assert!(r.frame().mix_only);
        // USB Audio is the 13th setting, and INDIV comes after ASGN.
        press(&mut r, front::UTILITY);
        r.apply(Command::Encoder(0, 12));
        run(&mut r, 300);
        assert!(r.frame().text().contains("USB Audio"), "{}", r.frame().text());
        press(&mut r, front::ENTER);
        r.apply(Command::Encoder(0, 1));
        run(&mut r, 300);
        press(&mut r, front::ENTER);
        assert!(!r.frame().mix_only, "{}", r.frame().text());
        run(&mut r, 5000);
        assert!(!r.frame().mix_only);
    }

    #[test]
    fn what_a_mac_program_plays_is_heard_and_leaves_usb_alone() {
        let Some(image) = image() else { return };
        let mut r = Runner::new(&Media::firmware(std::fs::read(&image).unwrap()).unwrap());
        r.run_until(4000);
        let (from, ring) = FromMac::synthetic();
        r.apply(Command::Usb(true));
        r.apply(Command::FromMac(Some(from)));
        let mut n = 0u32;
        let mut heard = |r: &mut Runner, to| {
            r.apply(Command::Sound(Some(to)));
            let mut peaks = [0f32; 2];
            for ms in 0..1500 {
                // A tone on the first channel only.
                ring.put(&std::array::from_fn::<[f32; 8], 96, _>(|i| [0.1 * ((n + i as u32) as f32 * std::f32::consts::TAU / 96.0).sin(), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]));
                n = (n + 96) % 9600;
                if ms == 1000 {
                    r.apply(Command::Record(true));
                }
                r.sound_step();
            }
            r.apply(Command::Record(false));
            for s in r.take.take().unwrap().iter() {
                peaks = [peaks[0].max(s[0].abs()), peaks[1].max(s[1].abs())];
            }
            peaks
        };
        for to in [To::Speakers, To::Usb] {
            let [left, right] = heard(&mut r, to);
            println!("{to:?}: {left} {right}");
            assert!(left > 0.01 && right < 0.002, "{to:?}: {left} {right}");
            assert!(r.details().from_mac.unwrap() > 0.09);
        }
        r.apply(Command::FromMac(None));
        assert!(r.m.bus.io.dsp.audio.usb.from_computer > 0, "the 14 channels go on");
        let [left, _] = heard(&mut r, To::Speakers);
        assert!(left < 0.002 && r.details().from_mac.is_none(), "{left}");
        assert_eq!(r.m.bus.io.dsp.audio.usb.from_computer, 0);
    }

    #[test]
    fn mac_programs_are_cut_off_when_the_cable_is_pulled() {
        let mut app = App::new();
        let ready = |app: &mut App, what| {
            let (tx, rx) = channel();
            app.opening_from_mac = Some(rx);
            assert!(!app.check_from_mac() && app.opening_from_mac.is_some());
            tx.send(what).unwrap();
            assert!(app.check_from_mac() && !app.opening_from_mac.is_some());
        };
        ready(&mut app, Ok(FromMac::synthetic().0));
        assert!(app.usb && app.from_mac.is_some());
        app.toggle_usb();
        assert!(!app.usb && !app.from_mac.is_some());
        // Refused: the cable stays as it was.
        ready(&mut app, Err("no".into()));
        assert!(!app.usb && !app.from_mac.is_some() && app.message.as_ref().unwrap().0.contains("no"));
    }

    /// macOS slows a real-time thread to a crawl if it works too long without a pause.
    #[test]
    fn starting_with_sound_is_not_held_back() {
        let Some(image) = image() else { return };
        let mut app = App::new();
        // With kits and patterns there is far more to do, if there are dumps.
        let dump = |name: &str| local(name).map(|path| Arc::new(std::fs::read(path).unwrap()));
        app.flash = dump("boot-flash.bin");
        app.nor = dump("sample-flash.bin");
        app.open(&[image]);
        // The window starts it again once it is there.
        app.restart();
        let start = Instant::now();
        assert!(wait(&mut app, |f| f.ms > 6000), "only {} ms after {:?}", app.frame.ms, start.elapsed());
        println!("{} 6 s of device time took {:?}", app.frame.text(), start.elapsed());
        assert!(start.elapsed() < Duration::from_secs(12), "{:?}", start.elapsed());
    }

    #[test]
    fn the_live_firmware_runs_and_answers_a_quick_click() {
        let Some(image) = image() else { return };
        let mut app = App::new();
        app.open(&[image]);
        assert!(app.run.as_ref().unwrap().media.known);
        assert!(wait(&mut app, |f| f.text().contains("PTN_001")), "{}", app.frame.text());
        app.press(front::START);
        app.release(front::START);
        // START's light comes on.
        assert!(wait(&mut app, |f| f.leds[27] > 100), "START doesn't light");
        app.run.as_ref().unwrap().engine.send(Command::Midi(Instant::now(), vec![0x99, 36, 127]));
        let start = Instant::now();
        while app.run.as_ref().unwrap().engine.details().midi_received < 3 {
            assert!(start.elapsed() < Duration::from_secs(15), "MIDI doesn't arrive");
            std::thread::sleep(Duration::from_millis(5));
        }
        app.toggle_recording();
        assert!(wait(&mut app, |f| f.recording >= Some(100)), "nothing recorded");
        app.toggle_recording();
        assert!(wait(&mut app, |f| f.recording.is_none()));
        let take = app.run.as_ref().unwrap().engine.take().expect("a recording");
        assert!(take.len() >= 9600, "{} samples", take.len());
        app.toggle_pause();
        std::thread::sleep(Duration::from_millis(100));
        let stopped = app.run.as_ref().unwrap().engine.frame().ms;
        std::thread::sleep(Duration::from_millis(100));
        assert_eq!(app.run.as_ref().unwrap().engine.frame().ms, stopped);
    }
}
