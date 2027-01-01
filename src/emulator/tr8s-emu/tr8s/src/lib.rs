//! Runs the TR-8S's own firmware: both processor cores and the sound DSPs, with models of the chips
//! around them.
//!
//! Start with [`machine::Machine`]. It holds everything, and does nothing until told how long to run.
//! It has no window and plays no sound; the `tr8s` command and the Mac app are built on it.
//!
//! ```no_run
//! use tr8s_emu::{front, machine::{Machine, flash_for}};
//!
//! let image = std::fs::read("firmware.bin")?;
//! // An empty memory. Give a 16 MB boot flash dump instead of `None` for real kits and patterns.
//! let mut tr8s = Machine::new(&image, flash_for(&image, None));
//! tr8s.run_ms(4000);
//! tr8s.button(front::ENTER, true);
//! tr8s.run_ms(60);
//! tr8s.button(front::ENTER, false);
//! tr8s.run_ms(500);
//! assert_eq!(tr8s.stopped(), None);
//! println!("{:?}", tr8s.bus.io.lcd.text());
//! # Ok::<(), std::io::Error>(())
//! ```
//!
//! | To | See |
//! | --- | --- |
//! | press buttons, send MIDI, plug things in | [`machine::Machine`], with the numbers in [`front`] |
//! | hear it | set `machine.bus.io.dsp.audio.on`, then read `out` in [`dsp::Audio`] |
//! | look at a device or its registers | [`io::Io`] |
//! | read the firmware's memory | [`bus::Bus::slice`] and [`bus::Bus::peek32`] |
//! | keep what the firmware saves | [`memory`] |
//!
//! `docs/architecture.md` explains how the parts work together, and `docs/hardware.md` what is
//! known of the real hardware.

#[cfg(translates)]
pub mod arm;
pub mod bus;
pub mod card;
pub mod cpu;
pub mod decode;
pub mod dsp;
pub mod empty;
pub mod firmware;
mod exec;
mod skip;
pub mod io;
#[cfg(target_os = "macos")]
pub mod mac;
pub mod machine;
pub mod front;
pub mod memory;
#[cfg(feature = "probe")]
pub mod probe;
pub mod stand_ins;
pub mod stretch;
pub mod tail;
mod urgent;
pub mod wav;

pub use urgent::urgent;
