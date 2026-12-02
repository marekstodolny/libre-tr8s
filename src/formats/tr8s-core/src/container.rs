//! The internal `.tr8s` preset container (`TR8S` magic).
//!
//! This is the decompressed preset image the unit loads: a 0x40-byte header
//! followed by 5 sections, each a 0x20-byte entry immediately followed by its
//! data. Sections observed in v3.00: `SYS` (1 × 0x2F0), `PTN` (128 × 0x5FB8),
//! `KIT` (128 × 0x520), `TONE` (1024 × 0x24), `PCMT` (1024 × 0x40).
//!
//! Writing recomputes every data CRC, every entry self-CRC and both header
//! CRCs, so an unmodified parse round-trips byte-for-byte while an edited
//! section stays valid.

use std::io::Write;
use std::path::Path;

use crate::error::{Error, Result};
use crate::header::Header;
use crate::model::{
    kits_from_section, patterns_from_section, tones_from_section, Kit, Pattern, Tone,
};
use crate::section::{self, Integrity, Section};

/// Magic at offset 0 (`b"TR8S"`).
pub const MAGIC: [u8; 4] = *b"TR8S";

/// Tag of the system/global section.
pub const TAG_SYS: &str = "SYS";
/// Tag of the pattern section.
pub const TAG_PTN: &str = "PTN";
/// Tag of the kit section.
pub const TAG_KIT: &str = "KIT";
/// Tag of the tone section.
pub const TAG_TONE: &str = "TONE";
/// Tag of the PCM sample-descriptor section.
pub const TAG_PCMT: &str = "PCMT";

/// A parsed `.tr8s` preset container.
#[derive(Debug, Clone)]
pub struct Container {
    /// Header, with all unresolved fields preserved.
    pub header: Header,
    /// Sections in file order.
    pub sections: Vec<Section>,
    /// Any bytes after the last section (empty for the fixtures).
    pub trailing: Vec<u8>,
}

impl Container {
    /// Create an empty container with a blank `TR8S` header.
    pub fn new(sections: Vec<Section>) -> Self {
        Self {
            header: Header::blank(MAGIC),
            sections,
            trailing: Vec::new(),
        }
    }

    /// Parse a complete `.tr8s` image from memory.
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

    /// Read and parse a `.tr8s` file.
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
}
