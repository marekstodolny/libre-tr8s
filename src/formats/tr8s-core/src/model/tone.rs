//! Tone records (0x24 bytes each).
//!
//! Confirmed fields:
//!
//! | offset | field |
//! |---|---|
//! | `+0x00` | 16-byte name (space or NUL padded) |
//! | `+0x10` | u16 category word |
//!
//! The low byte of the category word is the category index (BD = 1, SD = 2,
//! TOM = 3, ...). The high byte differs by container: `0x01` in the internal
//! `.tr8s` `TONE` section and `0x02` in T8P exports (where the word is
//! `0x200 | category`, e.g. `0x214` for `DEFAULT`). Bytes `+0x12..0x24` are
//! zero in every record inspected but are retained raw.

use crate::error::{Error, Result};
use crate::section::Section;
use crate::text::decode_name;

/// Size of one tone record.
pub const TONE_RECORD_LEN: usize = 0x24;

/// A tone record, with all unmapped bytes preserved.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Tone {
    record: Vec<u8>,
}

impl Tone {
    /// Wrap one tone record; the first [`TONE_RECORD_LEN`] bytes are used.
    pub fn parse(record: &[u8]) -> Result<Self> {
        if record.len() < TONE_RECORD_LEN {
            return Err(Error::Truncated {
                context: "tone record",
                need: TONE_RECORD_LEN,
                have: record.len(),
            });
        }
        Ok(Self {
            record: record[..TONE_RECORD_LEN].to_vec(),
        })
    }

    /// The complete record bytes.
    pub fn record(&self) -> &[u8] {
        &self.record
    }

    /// Raw 16-byte name field.
    pub fn name_bytes(&self) -> &[u8] {
        &self.record[..16]
    }

    /// Decoded, space/NUL-trimmed name.
    pub fn name(&self) -> String {
        decode_name(self.name_bytes())
    }

    /// The raw u16 category word at `+0x10`.
    pub fn category_word(&self) -> u16 {
        u16::from_le_bytes([self.record[0x10], self.record[0x11]])
    }

    /// The category index (low byte of the category word).
    pub fn category(&self) -> u8 {
        self.category_word() as u8
    }
}

/// Parse every record in a `TONE` section.
pub fn parse_section(section: &Section) -> Result<Vec<Tone>> {
    if section.stride as usize != TONE_RECORD_LEN {
        return Err(Error::invalid(format!(
            "TONE section stride 0x{:x}, expected 0x{:x}",
            section.stride, TONE_RECORD_LEN
        )));
    }
    let count = section
        .record_count()
        .ok_or_else(|| Error::invalid("TONE section size is not a multiple of its stride"))?;
    let mut tones = Vec::with_capacity(count);
    for record in section.records() {
        tones.push(Tone::parse(record)?);
    }
    Ok(tones)
}

/// Parse every tone record in a `TONE` section.
pub fn tones_from_section(section: &Section) -> Result<Vec<Tone>> {
    parse_section(section)
}
