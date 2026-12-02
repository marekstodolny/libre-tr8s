//! Pattern records (0x5FB8 bytes each).
//!
//! Confirmed header fields:
//!
//! | offset | field |
//! |---|---|
//! | `+0x00` | 16-byte space-padded name |
//! | `+0x10` | u16 tempo, BPM × 10 (`1420` = 142.0) |
//! | `+0x12` | u8 kit number (1-based) |
//! | `+0x30` | u8 A–H variation mask, bit0 = A |
//! | `+0x70` | u8 motion flag (0/1) |
//!
//! The body is ten 0x984-byte blocks followed by a 0x90-byte trailer. Block 0
//! carries the name/header; each block has a 16-entry `u32` array at `+0x354`
//! and a sparse event region at `+0x394..0x984`. The block-to-variation mapping
//! (A–H, FILL1, FILL2) is a working hypothesis; the event-word bit layout is
//! not solved, so [`VariationBlock::event_words`] exposes the raw words.

use crate::error::{Error, Result};
use crate::section::Section;
use crate::text::decode_name;

/// Size of one pattern record.
pub const PATTERN_RECORD_LEN: usize = 0x5FB8;
/// Size of one variation block.
pub const VARIATION_BLOCK_LEN: usize = 0x984;
/// Number of variation blocks in a record (A–H plus FILL1/FILL2).
pub const VARIATION_BLOCK_COUNT: usize = 10;
/// Trailing zero region after the ten blocks.
pub const VARIATION_TRAILER_LEN: usize =
    PATTERN_RECORD_LEN - VARIATION_BLOCK_COUNT * VARIATION_BLOCK_LEN;

/// Offset of the tempo field (`u16`, BPM × 10).
pub const TEMPO_OFFSET: usize = 0x10;
/// Offset of the kit number (`u8`).
pub const KIT_OFFSET: usize = 0x12;
/// Offset of the A–H variation mask (`u8`).
pub const VARIATION_MASK_OFFSET: usize = 0x30;
/// Offset of the motion flag (`u8`).
pub const MOTION_OFFSET: usize = 0x70;
/// Offset of the 16-entry `u32` array inside each variation block.
pub const DEFAULT_STEP_ARRAY_OFFSET: usize = 0x354;
/// Offset of the sparse event region inside each variation block.
pub const EVENT_REGION_OFFSET: usize = 0x394;

/// A pattern record. The complete bytes are retained so unmapped fields can be
/// inspected and so serialization of the enclosing section is lossless.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Pattern {
    record: Vec<u8>,
}

impl Pattern {
    /// Wrap one pattern record. The input may be longer than the record (for
    /// example a padded stride); the first [`PATTERN_RECORD_LEN`] bytes are
    /// used.
    pub fn parse(record: &[u8]) -> Result<Self> {
        if record.len() < PATTERN_RECORD_LEN {
            return Err(Error::Truncated {
                context: "pattern record",
                need: PATTERN_RECORD_LEN,
                have: record.len(),
            });
        }
        Ok(Self {
            record: record[..PATTERN_RECORD_LEN].to_vec(),
        })
    }

    /// The complete record bytes, including all unmapped fields.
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

    /// Tempo in tenths of a BPM as stored (`1420` = 142.0 BPM).
    pub fn tempo_x10(&self) -> u16 {
        u16::from_le_bytes([self.record[TEMPO_OFFSET], self.record[TEMPO_OFFSET + 1]])
    }

    /// Tempo in BPM.
    pub fn tempo_bpm(&self) -> f32 {
        self.tempo_x10() as f32 / 10.0
    }

    /// Kit number referenced by this pattern (1-based, as stored).
    pub fn kit(&self) -> u8 {
        self.record[KIT_OFFSET]
    }

    /// Raw A–H variation mask (`bit0 = A`).
    pub fn variation_mask(&self) -> u8 {
        self.record[VARIATION_MASK_OFFSET]
    }

    /// The mask rendered like the unit's listing: `"AB------"`.
    pub fn variation_letters(&self) -> String {
        (0..8)
            .map(|bit| {
                if self.variation_mask() & (1 << bit) != 0 {
                    (b'A' + bit as u8) as char
                } else {
                    '-'
                }
            })
            .collect()
    }

    /// Motion flag (`+0x70`, 0/1).
    pub fn motion(&self) -> bool {
        self.record[MOTION_OFFSET] != 0
    }

    /// Borrow one of the ten 0x984-byte variation blocks.
    pub fn variation_block(&self, index: usize) -> Option<VariationBlock<'_>> {
        if index >= VARIATION_BLOCK_COUNT {
            return None;
        }
        let start = index * VARIATION_BLOCK_LEN;
        Some(VariationBlock {
            index,
            bytes: &self.record[start..start + VARIATION_BLOCK_LEN],
        })
    }

    /// Iterate over all ten variation blocks.
    pub fn variation_blocks(&self) -> impl Iterator<Item = VariationBlock<'_>> {
        (0..VARIATION_BLOCK_COUNT).filter_map(move |index| self.variation_block(index))
    }
}

/// A borrowed view of one 0x984-byte variation block.
#[derive(Debug, Clone, Copy)]
pub struct VariationBlock<'a> {
    index: usize,
    bytes: &'a [u8],
}

impl<'a> VariationBlock<'a> {
    /// Zero-based block index (0..10).
    pub fn index(&self) -> usize {
        self.index
    }

    /// Human label for the block.
    ///
    /// The mapping is a working hypothesis: blocks 0–7 are variations A–H and
    /// blocks 8–9 are FILL1/FILL2, in that order.
    pub fn label(&self) -> &'static str {
        match self.index {
            0 => "A",
            1 => "B",
            2 => "C",
            3 => "D",
            4 => "E",
            5 => "F",
            6 => "G",
            7 => "H",
            8 => "FILL1",
            _ => "FILL2",
        }
    }

    /// The complete block bytes.
    pub fn bytes(&self) -> &'a [u8] {
        self.bytes
    }

    /// The 16 little-endian `u32` words at block offset `+0x354`.
    ///
    /// These are the always-present per-step words (typically `0x50`); the
    /// debug TSV shows dense 16-word arrays per instrument, but the binary
    /// layout of those per-instrument arrays is not yet established.
    pub fn default_step_words(&self) -> [u32; 16] {
        let mut words = [0u32; 16];
        for (step, word) in words.iter_mut().enumerate() {
            let offset = DEFAULT_STEP_ARRAY_OFFSET + step * 4;
            *word = u32::from_le_bytes([
                self.bytes[offset],
                self.bytes[offset + 1],
                self.bytes[offset + 2],
                self.bytes[offset + 3],
            ]);
        }
        words
    }

    /// The raw sparse event region (`+0x394..+0x984`).
    pub fn event_region(&self) -> &'a [u8] {
        &self.bytes[EVENT_REGION_OFFSET..]
    }

    /// All `u32` words in the sparse event region, in file order.
    ///
    /// Zero words are included. The event bit layout (flag bits and how steps
    /// and instruments are addressed) is unresolved, so these are raw words.
    pub fn event_words(&self) -> impl Iterator<Item = u32> + 'a {
        self.event_region()
            .chunks_exact(4)
            .map(|chunk| u32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]))
    }
}

/// Parse every record in a `PTN` section.
pub fn parse_section(section: &Section) -> Result<Vec<Pattern>> {
    if section.stride as usize != PATTERN_RECORD_LEN {
        return Err(Error::invalid(format!(
            "PTN section stride 0x{:x}, expected 0x{:x}",
            section.stride, PATTERN_RECORD_LEN
        )));
    }
    let count = section
        .record_count()
        .ok_or_else(|| Error::invalid("PTN section size is not a multiple of its stride"))?;
    let mut patterns = Vec::with_capacity(count);
    for record in section.records() {
        patterns.push(Pattern::parse(record)?);
    }
    Ok(patterns)
}

/// Parse every pattern record in a `PTN` section.
pub fn patterns_from_section(section: &Section) -> Result<Vec<Pattern>> {
    parse_section(section)
}
