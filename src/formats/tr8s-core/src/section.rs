//! The 0x20-byte section entry shared by `.tr8s` and T8P files.
//!
//! Both containers use the same entry shape; only the meaning of `field10`
//! differs (a record count in `.tr8s`, a section type code in T8P).
//!
//! ```text
//! +0x00  4 bytes  tag ("NAME", "PTN ", "KIT ", "TONE", "PCMT", "WAVE", "SYS ")
//! +0x04  u32      observed 0
//! +0x08  u32      size of the data that follows this entry
//! +0x0C  u32      observed 0
//! +0x10  u32      .tr8s: declared record count; T8P: section type
//! +0x14  u32      record stride (0 when the section is opaque)
//! +0x18  u32      CRC32 of the section data (0 = "not computed", as for WAVE)
//! +0x1C  u32      CRC32 of entry bytes 0x00..0x1C (self-CRC)
//! ```

use crate::crc::crc32;
use crate::error::{Error, Result};
use crate::header::{Header, HEADER_LEN};

/// Size of one section entry in bytes.
pub const ENTRY_LEN: usize = 0x20;

/// Maximum number of sections we are willing to parse. The formats use 5 or 6;
/// the cap keeps a corrupt count field from triggering a huge allocation.
const MAX_SECTIONS: usize = 1024;

/// One section entry plus the data that follows it.
#[derive(Debug, Clone)]
pub struct Section {
    /// Raw four-byte tag, including any trailing space.
    pub tag: [u8; 4],
    /// Unresolved entry word at `+0x04` (preserved verbatim).
    pub reserved0: u32,
    /// Unresolved entry word at `+0x0C` (preserved verbatim).
    pub reserved1: u32,
    /// `.tr8s`: declared record count. T8P: section type code.
    pub field10: u32,
    /// Record stride in bytes; 0 for opaque sections such as WAVE.
    pub stride: u32,
    /// Stored data CRC (`+0x18`). Only meaningful when `has_data_crc` is true.
    pub data_crc: u32,
    /// Stored entry self-CRC (`+0x1C`).
    pub entry_crc: u32,
    /// Whether the format records a data CRC for this section. `false` is used
    /// by the T8P WAVE section, whose CRC field is stored as zero.
    pub has_data_crc: bool,
    /// The section payload bytes.
    pub data: Vec<u8>,
}

impl Section {
    /// Create a new section whose data CRC will be computed on serialization.
    ///
    /// `tag` may be 1–4 printable ASCII characters; it is space padded.
    pub fn new(tag: &str, field10: u32, stride: u32, data: Vec<u8>) -> Result<Self> {
        Ok(Self {
            tag: tag_to_bytes(tag)?,
            reserved0: 0,
            reserved1: 0,
            field10,
            stride,
            data_crc: 0,
            entry_crc: 0,
            has_data_crc: true,
            data,
        })
    }

    /// Mark this section as carrying no data CRC (written as zero).
    pub fn without_data_crc(mut self) -> Self {
        self.has_data_crc = false;
        self.data_crc = 0;
        self
    }

    /// Decoded tag with trailing spaces and NULs removed (`"PTN "` → `"PTN"`).
    pub fn tag_name(&self) -> &str {
        std::str::from_utf8(&self.tag)
            .unwrap_or("????")
            .trim_end_matches([' ', '\0'])
    }

    /// Whether the tag, ignoring padding, is `tag`.
    pub fn matches_tag(&self, tag: &str) -> bool {
        self.tag_name() == tag
    }

    /// Number of whole records in the data, if the stride divides its length.
    pub fn record_count(&self) -> Option<usize> {
        let stride = self.stride as usize;
        if stride == 0 || !self.data.len().is_multiple_of(stride) {
            None
        } else {
            Some(self.data.len() / stride)
        }
    }

    /// Borrow one record by index.
    pub fn record(&self, index: usize) -> Option<&[u8]> {
        let stride = self.stride as usize;
        if stride == 0 || index >= self.record_count()? {
            return None;
        }
        let start = index * stride;
        Some(&self.data[start..start + stride])
    }

    /// Iterate over whole records. Non-divisible data yields no records; use
    /// [`Section::record_count`] to detect that case.
    pub fn records(&self) -> impl Iterator<Item = &[u8]> {
        let stride = self.stride as usize;
        let count = self.record_count().unwrap_or(0);
        let data: &[u8] = &self.data;
        (0..count).map(move |index| &data[index * stride..(index + 1) * stride])
    }

    /// Recompute the data CRC and compare it with the stored value.
    ///
    /// Returns `None` when the section does not record a data CRC (WAVE).
    pub fn data_crc_ok(&self) -> Option<bool> {
        if self.has_data_crc {
            Some(crc32(&self.data) == self.data_crc)
        } else {
            None
        }
    }

    /// Recompute the entry self-CRC over the *stored* fields and compare.
    pub fn entry_crc_ok(&self) -> bool {
        crc32(&self.raw_entry()[..0x1C]) == self.entry_crc
    }

    /// Rebuild the entry using the stored CRC values (for verification).
    pub fn raw_entry(&self) -> [u8; ENTRY_LEN] {
        self.entry_with_crc(self.data_crc)
    }

    /// Rebuild the entry with a freshly computed data CRC (for writing).
    pub fn to_entry(&self) -> [u8; ENTRY_LEN] {
        let data_crc = if self.has_data_crc {
            crc32(&self.data)
        } else {
            0
        };
        self.entry_with_crc(data_crc)
    }

    fn entry_with_crc(&self, data_crc: u32) -> [u8; ENTRY_LEN] {
        let mut entry = [0u8; ENTRY_LEN];
        entry[..4].copy_from_slice(&self.tag);
        entry[4..8].copy_from_slice(&self.reserved0.to_le_bytes());
        entry[8..12].copy_from_slice(&(self.data.len() as u32).to_le_bytes());
        entry[0x0C..0x10].copy_from_slice(&self.reserved1.to_le_bytes());
        entry[0x10..0x14].copy_from_slice(&self.field10.to_le_bytes());
        entry[0x14..0x18].copy_from_slice(&self.stride.to_le_bytes());
        entry[0x18..0x1C].copy_from_slice(&data_crc.to_le_bytes());
        let entry_crc = crc32(&entry[..0x1C]);
        entry[0x1C..0x20].copy_from_slice(&entry_crc.to_le_bytes());
        entry
    }
}

/// Per-section result of [`Integrity`] checking.
#[derive(Debug, Clone)]
pub struct SectionIntegrity {
    /// Decoded section tag.
    pub tag: String,
    /// Data CRC check; `None` when the section does not record one.
    pub data_crc_ok: Option<bool>,
    /// Entry self-CRC check.
    pub entry_crc_ok: bool,
}

/// Overall checksum report for a container or export.
#[derive(Debug, Clone)]
pub struct Integrity {
    /// Header `0x38` equals CRC32 of the stored section entries.
    pub header_entries_ok: bool,
    /// Header `0x3C` equals CRC32 of header bytes `0x00..0x3C`.
    pub header_self_ok: bool,
    /// Per-section checks, in file order.
    pub sections: Vec<SectionIntegrity>,
}

impl Integrity {
    /// True when both header CRCs and every recorded section CRC match.
    pub fn all_ok(&self) -> bool {
        self.header_entries_ok
            && self.header_self_ok
            && self
                .sections
                .iter()
                .all(|section| section.entry_crc_ok && section.data_crc_ok != Some(false))
    }
}

/// Parse `count` entries (each followed by its data) starting at offset 0x40.
///
/// Returns the sections and the offset where the section area ends.
pub(crate) fn parse_sections(bytes: &[u8], count: usize) -> Result<(Vec<Section>, usize)> {
    if count > MAX_SECTIONS {
        return Err(Error::invalid(format!(
            "implausible section count {count} (max {MAX_SECTIONS})"
        )));
    }
    if bytes.len() < HEADER_LEN {
        return Err(Error::Truncated {
            context: "container header",
            need: HEADER_LEN,
            have: bytes.len(),
        });
    }

    let mut sections = Vec::with_capacity(count);
    let mut offset = HEADER_LEN;
    for index in 0..count {
        let entry_end = offset + ENTRY_LEN;
        if entry_end > bytes.len() {
            return Err(Error::Truncated {
                context: "section entry",
                need: entry_end,
                have: bytes.len(),
            });
        }
        let entry = &bytes[offset..entry_end];

        let mut tag = [0u8; 4];
        tag.copy_from_slice(&entry[..4]);
        if !tag.iter().all(|byte| (0x20..=0x7E).contains(byte)) {
            return Err(Error::invalid(format!(
                "section {index}: tag {tag:?} is not printable ASCII"
            )));
        }

        let size = read_u32(entry, 0x08) as usize;
        let data_start = entry_end;
        let data_end = data_start
            .checked_add(size)
            .ok_or_else(|| Error::invalid(format!("section {index}: size overflow")))?;
        if data_end > bytes.len() {
            return Err(Error::Truncated {
                context: "section data",
                need: data_end,
                have: bytes.len(),
            });
        }

        let data_crc = read_u32(entry, 0x18);
        sections.push(Section {
            tag,
            reserved0: read_u32(entry, 0x04),
            reserved1: read_u32(entry, 0x0C),
            field10: read_u32(entry, 0x10),
            stride: read_u32(entry, 0x14),
            data_crc,
            entry_crc: read_u32(entry, 0x1C),
            has_data_crc: data_crc != 0,
            data: bytes[data_start..data_end].to_vec(),
        });
        offset = data_end;
    }
    Ok((sections, offset))
}

/// Serialize a header and its sections back into a complete file image.
///
/// The section count, every data CRC, every entry self-CRC and both header
/// CRCs are recomputed. Unknown header/entry fields are preserved.
pub(crate) fn serialize(header: &Header, sections: &[Section], trailing: &[u8]) -> Vec<u8> {
    let mut entries = Vec::with_capacity(sections.len() * ENTRY_LEN);
    for section in sections {
        entries.extend_from_slice(&section.to_entry());
    }

    let mut header_bytes = *header.raw();
    let count = u32::try_from(sections.len()).unwrap_or(u32::MAX);
    header_bytes[0x08..0x0C].copy_from_slice(&count.to_le_bytes());
    header_bytes[0x38..0x3C].copy_from_slice(&crc32(&entries).to_le_bytes());
    let header_crc = crc32(&header_bytes[..0x3C]);
    header_bytes[0x3C..0x40].copy_from_slice(&header_crc.to_le_bytes());

    let capacity = HEADER_LEN
        + entries.len()
        + sections
            .iter()
            .map(|section| section.data.len())
            .sum::<usize>()
        + trailing.len();
    let mut out = Vec::with_capacity(capacity);
    out.extend_from_slice(&header_bytes);
    for section in sections {
        out.extend_from_slice(&section.to_entry());
        out.extend_from_slice(&section.data);
    }
    out.extend_from_slice(trailing);
    out
}

/// Check the header CRCs and all stored section CRCs.
pub(crate) fn verify(header: &Header, sections: &[Section]) -> Integrity {
    let mut entries = Vec::with_capacity(sections.len() * ENTRY_LEN);
    for section in sections {
        entries.extend_from_slice(&section.raw_entry());
    }

    let header_entries_ok = crc32(&entries) == header.stored_entries_crc();
    let header_self_ok = crc32(&header.raw()[..0x3C]) == header.stored_self_crc();
    let sections = sections
        .iter()
        .map(|section| SectionIntegrity {
            tag: section.tag_name().to_string(),
            data_crc_ok: section.data_crc_ok(),
            entry_crc_ok: section.entry_crc_ok(),
        })
        .collect();

    Integrity {
        header_entries_ok,
        header_self_ok,
        sections,
    }
}

fn read_u32(bytes: &[u8], offset: usize) -> u32 {
    u32::from_le_bytes([
        bytes[offset],
        bytes[offset + 1],
        bytes[offset + 2],
        bytes[offset + 3],
    ])
}

fn tag_to_bytes(tag: &str) -> Result<[u8; 4]> {
    let bytes = tag.as_bytes();
    if bytes.is_empty()
        || bytes.len() > 4
        || !bytes
            .iter()
            .all(|byte| byte.is_ascii_graphic() || *byte == b' ')
    {
        return Err(Error::invalid(format!("invalid section tag {tag:?}")));
    }
    let mut tag = [b' '; 4];
    tag[..bytes.len()].copy_from_slice(bytes);
    Ok(tag)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tags_are_padded_and_trimmed() {
        let section = Section::new("PTN", 23, 0x5FB8, vec![0u8; 0x5FB8]).unwrap();
        assert_eq!(&section.tag, b"PTN ");
        assert_eq!(section.tag_name(), "PTN");
        assert!(section.matches_tag("PTN"));
        assert_eq!(section.record_count(), Some(1));
    }

    #[test]
    fn entry_crc_is_self_consistent() {
        let section = Section::new("TEST", 7, 4, vec![1, 2, 3, 4]).unwrap();
        let entry = section.to_entry();
        assert_eq!(&entry[..4], b"TEST");
        assert_eq!(read_u32(&entry, 0x08), 4);
        assert_eq!(read_u32(&entry, 0x18), crc32(&[1, 2, 3, 4]));
        assert_eq!(read_u32(&entry, 0x1C), crc32(&entry[..0x1C]));
    }
}
