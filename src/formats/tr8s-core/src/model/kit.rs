//! Kit records (0x520 bytes each).
//!
//! Only the 16-byte, space-padded name at `+0x00` is confirmed (it matches the
//! kit names in the export listing and the TSV dump). The remaining 0x510
//! bytes are retained verbatim until their layout is mapped.

use crate::error::{Error, Result};
use crate::section::Section;
use crate::text::decode_name;

/// Size of one kit record.
pub const KIT_RECORD_LEN: usize = 0x520;

/// A kit record, with all unmapped bytes preserved.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Kit {
    record: Vec<u8>,
}

impl Kit {
    /// Wrap one kit record; the first [`KIT_RECORD_LEN`] bytes are used.
    pub fn parse(record: &[u8]) -> Result<Self> {
        if record.len() < KIT_RECORD_LEN {
            return Err(Error::Truncated {
                context: "kit record",
                need: KIT_RECORD_LEN,
                have: record.len(),
            });
        }
        Ok(Self {
            record: record[..KIT_RECORD_LEN].to_vec(),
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

    /// Decoded, space-trimmed name.
    pub fn name(&self) -> String {
        decode_name(self.name_bytes())
    }
}

/// Parse every record in a `KIT` section.
pub fn parse_section(section: &Section) -> Result<Vec<Kit>> {
    if section.stride as usize != KIT_RECORD_LEN {
        return Err(Error::invalid(format!(
            "KIT section stride 0x{:x}, expected 0x{:x}",
            section.stride, KIT_RECORD_LEN
        )));
    }
    let count = section
        .record_count()
        .ok_or_else(|| Error::invalid("KIT section size is not a multiple of its stride"))?;
    let mut kits = Vec::with_capacity(count);
    for record in section.records() {
        kits.push(Kit::parse(record)?);
    }
    Ok(kits)
}

/// Parse every kit record in a `KIT` section.
pub fn kits_from_section(section: &Section) -> Result<Vec<Kit>> {
    parse_section(section)
}
