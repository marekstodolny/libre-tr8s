//! Typed views of the TR-8S object records.
//!
//! The binary layouts are only partly mapped. Each type keeps the complete
//! record and exposes the fields that have been confirmed against the exports,
//! the TSV dumps and the firmware; everything else is reachable as raw bytes.
//!
//! * [`Pattern`] — 0x5FB8-byte pattern: name, tempo, kit, A–H variation mask,
//!   motion flag, and the ten 0x984-byte variation blocks (A–H plus the two
//!   fills, as a working hypothesis) with their step arrays.
//! * [`Kit`] — 0x520-byte kit: the 16-byte name is mapped, the rest is raw.
//! * [`Tone`] — 0x24-byte tone: name and the category word at `+0x10`.
//! * [`StepGrid`] — the debug-TSV per-instrument, per-step words. This is the
//!   dense view the TSV exposes; the link from those words back to the sparse
//!   binary event encoding is still unresolved, so `StepGrid` is built from a
//!   TSV row, not from the binary record.

pub mod pattern;
pub mod step_grid;

mod kit;
mod tone;

pub use kit::{kits_from_section, Kit, KIT_RECORD_LEN};
pub use pattern::{
    patterns_from_section, Pattern, VariationBlock, DEFAULT_STEP_ARRAY_OFFSET, EVENT_REGION_OFFSET,
    MOTION_OFFSET, PATTERN_RECORD_LEN, TEMPO_OFFSET, VARIATION_BLOCK_COUNT, VARIATION_BLOCK_LEN,
    VARIATION_MASK_OFFSET,
};
pub use step_grid::{StepGrid, INSTRUMENT_COUNT, STEP_COUNT};
pub use tone::{tones_from_section, Tone, TONE_RECORD_LEN};

use crate::error::Result;
use crate::section::Section;

/// Parse every pattern record in a `PTN` section.
pub fn patterns(section: &Section) -> Result<Vec<Pattern>> {
    patterns_from_section(section)
}

/// Parse every kit record in a `KIT` section.
pub fn kits(section: &Section) -> Result<Vec<Kit>> {
    kits_from_section(section)
}

/// Parse every tone record in a `TONE` section.
pub fn tones(section: &Section) -> Result<Vec<Tone>> {
    tones_from_section(section)
}
