//! Parsers and writers for Roland TR-8S data files.
//!
//! The crate is intentionally dependency-free (Rust standard library only) so
//! it builds on machines without network access. It covers three file families:
//!
//! * [`container`] — the internal `.tr8s` preset container (`TR8S` magic,
//!   0x40-byte header, `SYS`/`PTN`/`KIT`/`TONE`/`PCMT` sections).
//! * [`t8p`] — the sparse `T8P ` pattern export produced by the unit, including
//!   the opaque `WAVE` sample section.
//! * [`tsv`] — the debug-menu parameter dumps (header `GROUP:Name`, cells
//!   `display (raw)`).
//!
//! [`model`] layers typed `Pattern`, `Kit` and `Tone` views over the raw
//! records. Fields whose layout is not yet known are kept as raw bytes by the
//! container/section types and are never discarded on a round trip.
//!
//! Everything is byte-oriented and little-endian, matching the documented
//! formats in `analysis/`.
//!
//! # Example
//!
//! ```no_run
//! use tr8s_core::t8p::T8p;
//!
//! let bytes = std::fs::read("tr8s_ptn.t8p")?;
//! let export = T8p::parse(&bytes)?;
//! for pattern in export.patterns()? {
//!     println!("{} @ {:.1} BPM", pattern.name(), pattern.tempo_bpm());
//! }
//! // Serializing writes recomputed CRCs; an unmodified file is byte-identical.
//! assert_eq!(export.to_bytes(), bytes);
//! # Ok::<(), tr8s_core::Error>(())
//! ```

#![forbid(unsafe_code)]

pub mod container;
pub mod crc;
pub mod error;
pub mod header;
pub mod model;
pub mod section;
pub mod t8p;
pub mod tsv;

mod text;

pub use error::{Error, Result};
pub use header::{Header, HEADER_LEN};
pub use section::{Integrity, Section, SectionIntegrity, ENTRY_LEN};
