//! The `T8P ` pattern-export container.
//!
//! Unlike the internal preset image, a T8P export is *sparse*: it contains only
//! the items in use, packed in name order with no 128-slot table. Observed
//! sections: `NAME` (16-byte names), `PTN ` (0x5FB8 records), `KIT ` (0x520),
//! `TONE` (0x24), `PCMT` (0x40) and `WAVE` (an opaque run of `SMPL` sample
//! blocks).
//!
//! The WAVE section records no data CRC (its entry field is zero), so it is
//! kept as opaque bytes and its entry is written with a zero CRC. All other
//! CRCs are verified and recomputed like the internal container.

use std::io::Write;
use std::path::Path;

use crate::error::{Error, Result};
use crate::header::Header;
use crate::model::{
    kits_from_section, patterns_from_section, tones_from_section, Kit, Pattern, Tone,
};
use crate::section::{self, Integrity, Section};

/// Magic at offset 0 (`b"T8P "`).
pub const MAGIC: [u8; 4] = *b"T8P ";

/// Tag of the pattern-name table.
pub const TAG_NAME: &str = "NAME";
/// Tag of the pattern records.
pub const TAG_PTN: &str = "PTN";
/// Tag of the kit records.
pub const TAG_KIT: &str = "KIT";
/// Tag of the tone records.
pub const TAG_TONE: &str = "TONE";
/// Tag of the PCM sample-descriptor records.
pub const TAG_PCMT: &str = "PCMT";
/// Tag of the opaque sample container.
pub const TAG_WAVE: &str = "WAVE";

/// A parsed T8P export.
#[derive(Debug, Clone)]
pub struct T8p {
    /// Header, with all unresolved fields preserved.
    pub header: Header,
    /// Sections in file order.
    pub sections: Vec<Section>,
    /// Any bytes after the last section (empty for the fixture).
    pub trailing: Vec<u8>,
}

impl T8p {
    /// Create an empty export with a blank `T8P ` header.
    pub fn new(sections: Vec<Section>) -> Self {
        Self {
            header: Header::blank(MAGIC),
            sections,
            trailing: Vec::new(),
        }
    }

    /// Parse a complete T8P image from memory.
    pub fn parse(bytes: &[u8]) -> Result<Self> {
        let header = Header::parse(bytes)?;
        let found = header.magic();
        if found != MAGIC {
            return Err(Error::BadMagic {
                expected: MAGIC,
                found,
            });
        }
        let count = header.count() as usize;
        let (sections, end) = section::parse_sections(bytes, count)?;
        Ok(Self {
            header,
            sections,
            trailing: bytes[end..].to_vec(),
        })
    }

    /// Read and parse a `.t8p` file.
    pub fn read(path: impl AsRef<Path>) -> Result<Self> {
        let bytes = std::fs::read(path)?;
        Self::parse(&bytes)
    }

    /// Serialize back to a complete file image, recomputing every checksum.
    pub fn to_bytes(&self) -> Vec<u8> {
        section::serialize(&self.header, &self.sections, &self.trailing)
    }

    /// Write the serialized image to any [`Write`].
    pub fn write_to(&self, writer: &mut impl Write) -> Result<()> {
        writer.write_all(&self.to_bytes())?;
        Ok(())
    }

    /// Find the first section whose tag (ignoring padding) equals `tag`.
    pub fn section(&self, tag: &str) -> Option<&Section> {
        self.sections
            .iter()
            .find(|section| section.matches_tag(tag))
    }

    /// Find a section or report it as missing.
    pub fn require_section(&self, tag: &str) -> Result<&Section> {
        self.section(tag)
            .ok_or_else(|| Error::invalid(format!("missing section {tag:?}")))
    }

    /// Recompute and compare every header and section checksum.
    pub fn verify(&self) -> Integrity {
        section::verify(&self.header, &self.sections)
    }

    /// Typed view of the `PTN` section.
    pub fn patterns(&self) -> Result<Vec<Pattern>> {
        patterns_from_section(self.require_section(TAG_PTN)?)
    }

    /// Typed view of the `KIT` section.
    pub fn kits(&self) -> Result<Vec<Kit>> {
        kits_from_section(self.require_section(TAG_KIT)?)
    }

    /// Typed view of the `TONE` section.
    pub fn tones(&self) -> Result<Vec<Tone>> {
        tones_from_section(self.require_section(TAG_TONE)?)
    }

    /// Split the opaque `WAVE` section into its back-to-back `SMPL` blocks.
    pub fn wave_blocks(&self) -> Result<Vec<WaveBlock<'_>>> {
        let wave = self.require_section(TAG_WAVE)?;
        WaveBlock::parse_all(&wave.data)
    }
}

/// One `SMPL` sample block inside the WAVE section.
///
/// ```text
/// +0x00  "SMPL"
/// +0x04  u32   alloc: payload bytes (multiple of 0x20000), header excluded
/// +0x08  8 B   per-sample id (meaning unresolved, preserved)
/// +0x10  alloc bytes of payload (planar 16-bit signed PCM and padding)
/// ```
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WaveBlock<'a> {
    /// Offset of the block from the start of the WAVE data.
    pub offset: usize,
    /// Declared payload length.
    pub alloc: u32,
    /// The unresolved 8-byte per-sample id.
    pub uid: [u8; 8],
    /// The payload bytes (exactly `alloc` long).
    pub payload: &'a [u8],
}

impl<'a> WaveBlock<'a> {
    /// Parse a whole WAVE section. The section must be an exact run of `SMPL`
    /// blocks; a bad magic or a short payload is an error rather than silently
    /// truncated data.
    pub fn parse_all(data: &'a [u8]) -> Result<Vec<Self>> {
        const HEADER: usize = 0x10;
        let mut blocks = Vec::new();
        let mut offset = 0usize;
        while offset < data.len() {
            let header_end = offset + HEADER;
            if header_end > data.len() {
                return Err(Error::Truncated {
                    context: "WAVE block header",
                    need: header_end,
                    have: data.len(),
                });
            }
            if &data[offset..offset + 4] != b"SMPL" {
                return Err(Error::invalid(format!(
                    "WAVE block at 0x{offset:x}: expected \"SMPL\" magic, found {:02x?}",
                    &data[offset..offset + 4]
                )));
            }
            let alloc = u32::from_le_bytes([
                data[offset + 4],
                data[offset + 5],
                data[offset + 6],
                data[offset + 7],
            ]);
            let payload_start = header_end;
            let end = payload_start.checked_add(alloc as usize).ok_or_else(|| {
                Error::invalid(format!("WAVE block at 0x{offset:x}: size overflow"))
            })?;
            if end > data.len() {
                return Err(Error::Truncated {
                    context: "WAVE block payload",
                    need: end,
                    have: data.len(),
                });
            }
            let mut uid = [0u8; 8];
            uid.copy_from_slice(&data[offset + 8..offset + 16]);
            blocks.push(Self {
                offset,
                alloc,
                uid,
                payload: &data[payload_start..end],
            });
            offset = end;
        }
        Ok(blocks)
    }
}
