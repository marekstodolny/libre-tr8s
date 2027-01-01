//! The form for the three files a run starts from. It is the start screen, and the folder in the toolbar
//! shows it while the firmware runs.

use crate::recent::{Files, Kind};
use crate::theme::*;
use crate::{App, FLASH_SIZE, LARGEST_DUMP, Media, file_name, memory::Memory};
use rune::{El, FileDialogOptions, Tx, col, el, row};
use std::path::{Path, PathBuf};
use std::sync::Arc;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Slot {
    Firmware,
    Memory,
    Samples,
}

pub const SLOTS: [Slot; 3] = [Slot::Firmware, Slot::Memory, Slot::Samples];

impl Slot {
    fn title(self) -> &'static str {
        match self {
            Slot::Firmware => "Firmware",
            Slot::Memory => "Kits and patterns",
            Slot::Samples => "Samples",
        }
    }

    fn about(self) -> &'static str {
        match self {
            Slot::Firmware => "Needed. The v3.00 main image, or usbdiag or The Construct OS, which work without the other two.",
            Slot::Memory => "Optional. The full 16 MB boot flash dump. Without it, the memory starts empty.",
            Slot::Samples => "Optional. The sample flash (NOR) dump. Without it, made-up sounds stand in for recordings.",
        }
    }

    fn choose(self) -> &'static str {
        match self {
            Slot::Firmware => "Choose Firmware",
            Slot::Memory => "Choose Boot Flash Dump",
            Slot::Samples => "Choose Sample Flash Dump",
        }
    }

    fn remove(self) -> &'static str {
        match self {
            Slot::Firmware => "Remove firmware",
            Slot::Memory => "Remove kits and patterns",
            Slot::Samples => "Remove samples",
        }
    }
}

/// Sample flash has the date it was written at the end of its first megabyte, as in `17/12/27 20:20`.
fn dated(bytes: &[u8]) -> bool {
    const AT: usize = 0xfffe0;
    bytes.get(AT..AT + 14).is_some_and(|date| date.iter().zip(b"00/00/00 00:00").all(|(&b, &form)| if form == b'0' { b.is_ascii_digit() } else { b == form }))
}

/// Which of the files this is, if that can be told.
pub fn slot_of(bytes: &[u8]) -> Option<Slot> {
    match () {
        // It holds the firmware too, so its size is what tells it apart.
        _ if bytes.len() == FLASH_SIZE => Some(Slot::Memory),
        _ if dated(bytes) => Some(Slot::Samples),
        _ if tr8s_emu::firmware::image(bytes.to_vec()).is_ok() => Some(Slot::Firmware),
        _ => None,
    }
}

impl Files {
    pub fn get(&self, slot: Slot) -> Option<&PathBuf> {
        match slot {
            Slot::Firmware => self.firmware.as_ref(),
            Slot::Memory => self.flash.as_ref(),
            Slot::Samples => self.samples.as_ref(),
        }
    }

    pub fn set(&mut self, slot: Slot, path: Option<PathBuf>) {
        match slot {
            Slot::Firmware => self.firmware = path,
            Slot::Memory => self.flash = path,
            Slot::Samples => self.samples = path,
        }
    }
}

impl App {
    pub fn choosing(&self) -> bool {
        self.run.is_none() || self.form_open
    }

    /// Shows the form with the files that are running, or puts it away.
    pub fn toggle_form(&mut self) {
        if self.run.is_none() {
            return;
        }
        self.form_open = !self.form_open;
        self.form = self.files.clone();
    }

    /// Files someone opened or dropped: into the form while it shows, else straight into the machine.
    pub fn take_files(&mut self, paths: &[PathBuf]) {
        if !self.choosing() {
            return self.open(paths);
        }
        let extension = |p: &Path, of: &str| p.extension().is_some_and(|e| e.eq_ignore_ascii_case(of));
        for path in paths {
            let large = std::fs::metadata(path).is_ok_and(|m| m.len() > LARGEST_DUMP);
            if large || extension(path, "wav") || extension(path, "img") || extension(path, crate::keeper::EXTENSION) {
                self.open(std::slice::from_ref(path));
            } else {
                self.place(path, None);
            }
        }
    }

    /// Puts a file in the form: in the slot it was chosen for, or in its own if it is plainly another.
    pub fn place(&mut self, path: &Path, wanted: Option<Slot>) {
        let name = file_name(path);
        if std::fs::metadata(path).is_ok_and(|m| m.len() > LARGEST_DUMP) {
            return self.say(format!("{name} is too large to be one of these files."));
        }
        let bytes = match std::fs::read(path) {
            Ok(b) => b,
            Err(e) => return self.say(format!("Couldn't open {name}: {e}")),
        };
        if Memory::is_one(&bytes) {
            return self.say(format!("{name} is memory the emulator saved. Start first, then open it with ⌘O."));
        }
        let slot = match (slot_of(&bytes), wanted) {
            (Some(slot), _) => slot,
            // A dump of only some of the samples may lack what tells it apart.
            (None, Some(Slot::Samples)) => Slot::Samples,
            (None, Some(Slot::Memory)) => return self.say(format!("{name} isn't a full boot flash dump, which is 16 MB.")),
            (None, Some(Slot::Firmware)) => {
                let why = Media::firmware(bytes).err().unwrap_or_default();
                return self.say(format!("Couldn't open {name}: {why}."));
            }
            (None, None) => return self.say(format!("Can't tell what {name} is. Use the Choose button for what it should be.")),
        };
        self.message = None;
        if wanted.is_some_and(|w| w != slot) {
            self.say(format!("{name} belongs under {}, so it went there.", slot.title()));
        }
        self.form.set(slot, Some(path.into()));
    }

    /// Starts with the files in the form. If one can't be used, everything stays as it was.
    pub fn start_form(&mut self) {
        let form = self.form.clone();
        let Some(firmware) = &form.firmware else { return self.say("Choose the firmware first.") };
        let read = |path: &PathBuf| std::fs::read(path).map_err(|e| format!("Couldn't open {}: {e}", file_name(path)));
        let load = |path: &Option<PathBuf>| path.as_ref().map(read).transpose().map(|b| b.map(Arc::new));
        let media = read(firmware).and_then(|b| Media::firmware(b).map_err(|e| format!("Couldn't open {}: {e}.", file_name(firmware))));
        let (media, flash, nor) = match (media, load(&form.flash), load(&form.samples)) {
            (Ok(m), Ok(f), Ok(n)) => (m, f, n),
            (Err(e), ..) | (_, Err(e), _) | (.., Err(e)) => return self.say(e),
        };
        if flash.as_ref().is_some_and(|f| f.len() != FLASH_SIZE) {
            return self.say(format!("{} is no longer a boot flash dump.", file_name(form.flash.as_ref().unwrap())));
        }
        (self.flash, self.nor) = (flash, nor);
        for slot in SLOTS.into_iter().rev() {
            if let Some(path) = form.get(slot) {
                self.originals.push(path.clone());
                self.note(if slot == Slot::Samples { Kind::Samples } else { Kind::File }, path);
            }
        }
        let name = file_name(firmware);
        self.files = form;
        self.start(media, name);
    }
}

fn choose(slot: Slot, tx: &mut Tx) {
    let options = FileDialogOptions { title: slot.choose().into(), filters: vec![("Binary images".into(), vec!["bin".into()])], ..Default::default() };
    tx.open_file(options, move |s: &mut App, answer, _| {
        if let Some(path) = s.picked(answer) {
            s.place(&path, Some(slot));
        }
    });
}

pub fn slot_row(app: &App, ui: Ui, slot: Slot) -> El {
    let path = app.form.get(slot);
    let file = match path {
        Some(p) => t(file_name(p), BODY, ui.accent).help(p.display().to_string()),
        None => t("None chosen", BODY, ui.faint),
    };
    let text = col().grow(1.0).flex_basis(0.0).min_w(0.0).gap(4.0).child(t(slot.title(), STRONG, ui.ink)).child(para(slot.about(), SMALL, ui.dim)).child(file.shrink().truncate());
    let mut line = row().key(slot.title()).w_full().center_y().gap(8.0).px(16.0).py(12.0).child(text);
    if path.is_some() {
        line = line.child(button(ui, "Remove", false, move |s: &mut App, _| s.form.set(slot, None)).label(slot.remove()));
    }
    line.child(button(ui, "Choose…", path.is_none() && slot == Slot::Firmware, move |_: &mut App, tx| choose(slot, tx)).label(slot.choose()))
}

pub fn view(app: &App, ui: Ui, height: f32) -> El {
    let running = app.run.is_some();
    let mut slots = col().w_full().radius(10.0).fill(ui.chrome);
    for (n, slot) in SLOTS.into_iter().enumerate() {
        if n > 0 {
            slots = slots.child(hrule(ui));
        }
        slots = slots.child(slot_row(app, ui, slot));
    }
    let mut foot = row().w_full().center_y().gap(8.0).child(t("You can also drop them all here at once. They are remembered for next time.", SMALL, ui.dim)).child(el().grow(1.0));
    if running {
        foot = foot.child(button(ui, "Cancel", false, |s: &mut App, _| s.toggle_form()));
    }
    if app.form.firmware.is_some() {
        foot = foot.child(button(ui, if running { "Restart With These" } else { "Start" }, true, |s: &mut App, _| s.start_form()));
    }
    col().w_full().h(height).center().child(
        col().w(680.0).gap(14.0).child(t(if running { "Files" } else { "Start the TR-8S" }, TITLE, ui.ink)).child(slots).child(foot),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn samples() -> Vec<u8> {
        let mut bytes = vec![0; 4 << 20];
        bytes[0xfffe0..0xfffee].copy_from_slice(b"17/12/27 20:20");
        bytes
    }

    #[test]
    fn real_files_are_told_apart() {
        for (name, slot) in [("firmware.bin", Slot::Firmware), ("boot-flash.bin", Slot::Memory), ("sample-flash.bin", Slot::Samples)] {
            let Some(path) = crate::tests::local(name) else { continue };
            assert_eq!(slot_of(&std::fs::read(path).unwrap()), Some(slot));
        }
        assert_eq!(slot_of(&[1; 0x1_0000]), None);
    }

    #[test]
    fn usbdiag_needs_nothing_else() {
        use crate::tests::local;
        let Some(update) = local("usbdiag.bin") else { return };
        let shows = |app: &App| {
            let start = std::time::Instant::now();
            while start.elapsed().as_secs() < 15 {
                if app.run.as_ref().unwrap().engine.frame().text().contains("usbdiag") {
                    return true;
                }
                std::thread::sleep(std::time::Duration::from_millis(5));
            }
            false
        };
        let mut app = App::new();
        app.sound = false;
        app.take_files(std::slice::from_ref(&update));
        assert_eq!(app.form, Files { firmware: Some(update), ..Default::default() });
        app.start_form();
        assert!(shows(&app));

        // Nor do the other files of the last run get in its way.
        let (Some(flash), Some(samples)) = (local("boot-flash.bin"), local("sample-flash.bin")) else { return };
        app.toggle_form();
        app.take_files(&[flash, samples]);
        assert!(app.form.flash.is_some() && app.form.samples.is_some());
        app.start_form();
        assert!(shows(&app));
    }

    #[test]
    fn files_go_where_they_belong_and_start_together() {
        let Some(image) = crate::tests::image() else { return };
        let dir = std::env::temp_dir().join(format!("tr8s-app-files-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let file = |name: &str, bytes: Vec<u8>| {
            let path = dir.join(name);
            std::fs::write(&path, bytes).unwrap();
            path
        };
        let (flash, nor, part) = (file("flash.bin", vec![0xff; FLASH_SIZE]), file("nor.bin", samples()), file("part.bin", vec![1; 4096]));
        let mut app = App::new();
        app.sound = false;

        // One that is plainly something else moves, and says so.
        app.place(&nor, Some(Slot::Firmware));
        assert_eq!(app.form, Files { samples: Some(nor.clone()), ..Default::default() });
        assert!(app.message.as_ref().unwrap().0.contains("belongs under Samples"));
        // One that can't be told is taken for samples only when chosen as that.
        app.take_files(std::slice::from_ref(&part));
        assert_eq!(app.form.samples, Some(nor.clone()));
        assert!(app.message.as_ref().unwrap().0.contains("Can't tell"));
        app.place(&part, Some(Slot::Samples));
        assert_eq!(app.form.samples, Some(part.clone()));
        app.start_form();
        assert!(app.run.is_none(), "there is no firmware yet");

        // All at once, in any order.
        app.take_files(&[nor.clone(), image.clone(), flash.clone()]);
        assert!(app.run.is_none(), "nothing starts before Start");
        app.start_form();
        let all = Files { firmware: Some(image), flash: Some(flash.clone()), samples: Some(nor.clone()) };
        assert!(app.run.is_some() && !app.choosing());
        assert_eq!(app.files, all);

        // A file that has gone leaves the machine running as it was.
        app.toggle_form();
        assert!(app.choosing());
        std::fs::rename(&flash, dir.join("moved.bin")).unwrap();
        app.start_form();
        assert!(app.run.is_some() && app.choosing() && app.message.as_ref().unwrap().0.contains("flash.bin"));
        assert!(app.flash.is_some());
        app.toggle_form();

        // Open takes samples too while the firmware runs.
        app.nor = None;
        app.take_files(std::slice::from_ref(&nor));
        assert_eq!(app.nor.as_ref().unwrap().len(), 4 << 20);
        assert_eq!(app.files.samples, Some(nor));
        std::fs::remove_dir_all(dir).unwrap();
    }
}
