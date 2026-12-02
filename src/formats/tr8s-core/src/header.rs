//! The shared 0x40-byte header used by `.tr8s` containers and T8P exports.
//!
//! Layout (both formats):
//!
//! ```text
//! 0x00  magic             "TR8S" or "T8P "
//! 0x04  u32               observed 0
//! 0x08  u32               section count
//! 0x0C  u32               observed 0
//! 0x10  16 bytes          space-padded container/export name
//! 0x20  12 bytes          unresolved container id (preserved verbatim)
//! 0x2C  12 bytes          observed zero
//! 0x38  u32               CRC32 of the concatenated 0x20-byte section entries
//! 0x3C  u32               CRC32 of header bytes 0x00..0x3C
//! ```
//!
//! The whole header is kept as raw bytes so unresolved fields survive a read /
//! write round trip. Only the count and the two CRC fields are recomputed when
//! a file is serialized.

use crate::error::{Error, Result};
use crate::text::{decode_name, encode_name};

/// Size of the container header in bytes.
pub const HEADER_LEN: usize = 0x40;

/// Offset of the section count field.
pub const COUNT_OFFSET: usize = 0x08;
/// Offset of the CRC over the concatenated section entries.
pub const ENTRIES_CRC_OFFSET: usize = 0x38;
/// Offset of the CRC over header bytes `0x00..0x3C`.
pub const SELF_CRC_OFFSET: usize = 0x3C;

fn read_u32(bytes: &[u8], offset: usize) -> u32 {
    u32::from_le_bytes([
        bytes[offset],
        bytes[offset + 1],
        bytes[offset + 2],
        bytes[offset + 3],
    ])
}

/// A parsed, byte-preserving container header.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Header {
    raw: [u8; HEADER_LEN],
}

impl Header {
    /// Create a blank header for a new container with the given magic.
    ///
    /// The name field is filled with spaces; all other unknown bytes are zero.
    pub fn blank(magic: [u8; 4]) -> Self {
        let mut raw = [0u8; HEADER_LEN];
        raw[..4].copy_from_slice(&magic);
        raw[0x10..0x20].fill(b' ');
        Self { raw }
    }

    /// Copy a header out of the first 0x40 bytes of `bytes`.
    pub fn parse(bytes: &[u8]) -> Result<Self> {
        if bytes.len() < HEADER_LEN {
            return Err(Error::Truncated {
                context: "container header",
                need: HEADER_LEN,
                have: bytes.len(),
            });
        }
        let mut raw = [0u8; HEADER_LEN];
        raw.copy_from_slice(&bytes[..HEADER_LEN]);
        Ok(Self { raw })
    }

    /// Raw header bytes, including all unknown/reserved fields.
    pub fn raw(&self) -> &[u8; HEADER_LEN] {
        &self.raw
    }

    /// Mutable raw header bytes, for callers that intentionally edit unknown
    /// fields. CRC fields are overwritten on serialization.
    pub fn raw_mut(&mut self) -> &mut [u8; HEADER_LEN] {
        &mut self.raw
    }

    /// The four-byte magic (`b"TR8S"` or `b"T8P "`).
    pub fn magic(&self) -> [u8; 4] {
        [self.raw[0], self.raw[1], self.raw[2], self.raw[3]]
    }

    /// Decoded, space-trimmed container/export name.
    pub fn name(&self) -> String {
        decode_name(&self.raw[0x10..0x20])
    }

    /// Replace the 16-byte name field, padding with spaces and truncating.
    pub fn set_name(&mut self, name: &str) {
        self.raw[0x10..0x20].copy_from_slice(&encode_name(name));
    }

    /// The unresolved 12-byte identifier at `0x20` (preserved verbatim).
    pub fn container_id(&self) -> &[u8] {
        &self.raw[0x20..0x2C]
    }

    /// Section count stored at `0x08`.
    pub fn count(&self) -> u32 {
        read_u32(&self.raw, COUNT_OFFSET)
    }

    /// Stored CRC over the concatenated section entries (`0x38`).
    pub fn stored_entries_crc(&self) -> u32 {
        read_u32(&self.raw, ENTRIES_CRC_OFFSET)
    }

    /// Stored CRC over `header[0x00..0x3C]` (`0x3C`).
    pub fn stored_self_crc(&self) -> u32 {
        read_u32(&self.raw, SELF_CRC_OFFSET)
    }
}
