//! Dense per-instrument, per-step words as shown by the debug PATTERN TSV.
//!
//! The PATTERN dump has ten `VAR_x`/`FILLy` groups of 402 columns. Inside each
//! group, `INSTnn PTN` appears 16 times (one column per step) and holds the
//! step word for instrument `nn`. Because those header names repeat, the table
//! is read by *column index*, which is what [`Table::column_indices`] provides.
//!
//! The TSV is a decoded view: the words are not stored densely in the binary
//! pattern record, whose event region uses a sparse flag encoding that is not
//! yet solved. This type therefore documents the TSV view and is not built
//! from a [`crate::model::Pattern`].

use crate::error::{Error, Result};
use crate::tsv::Table;

/// Instruments per variation (BD, SD, LT, MT, HT, RS, HC, CH, OH, CC, RC).
pub const INSTRUMENT_COUNT: usize = 11;

/// Steps per variation.
pub const STEP_COUNT: usize = 16;

/// A 11 × 16 grid of raw step words for one pattern variation.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct StepGrid {
    /// `words[instrument][step]`, instruments in TSV order (INST01 = index 0).
    pub words: [[u32; STEP_COUNT]; INSTRUMENT_COUNT],
}

impl StepGrid {
    /// TSV column-group prefix for a zero-based variation index.
    ///
    /// 0–7 → `VAR_A`..`VAR_H`, 8 → `FILL1`, 9 → `FILL2`, matching the ten
    /// variation blocks hypothesised in [`crate::model::pattern`].
    pub fn variation_prefix(index: usize) -> Option<&'static str> {
        Some(match index {
            0 => "VAR_A",
            1 => "VAR_B",
            2 => "VAR_C",
            3 => "VAR_D",
            4 => "VAR_E",
            5 => "VAR_F",
            6 => "VAR_G",
            7 => "VAR_H",
            8 => "FILL1",
            9 => "FILL2",
            _ => return None,
        })
    }

    /// Build the grid for a zero-based variation index from one TSV data row.
    pub fn from_pattern_row(table: &Table, row: usize, variation_index: usize) -> Result<Self> {
        let prefix = Self::variation_prefix(variation_index).ok_or_else(|| {
            Error::invalid(format!(
                "variation index {variation_index} out of range (expected 0..10)"
            ))
        })?;
        Self::from_tsv_row(table, row, prefix)
    }

    /// Build the grid from one TSV row and a column prefix such as `"VAR_A"`.
    ///
    /// Every `prefix:INSTnn PTN` name must occur exactly [`STEP_COUNT`] times,
    /// and each cell's raw text must parse as a `u32` (decimal or `0x` hex).
    pub fn from_tsv_row(table: &Table, row: usize, prefix: &str) -> Result<Self> {
        let mut grid = Self::default();
        for instrument in 0..INSTRUMENT_COUNT {
            let column = format!("{prefix}:INST{:02} PTN", instrument + 1);
            let indices: Vec<usize> = table.column_indices(&column).collect();
            if indices.len() != STEP_COUNT {
                return Err(Error::invalid(format!(
                    "column {column:?}: expected {STEP_COUNT} step columns, found {}",
                    indices.len()
                )));
            }
            for (step, &column_index) in indices.iter().enumerate() {
                let cell = table.cell(row, column_index).ok_or_else(|| {
                    Error::invalid(format!(
                        "TSV row {row}: missing column {column_index} ({column:?} step {})",
                        step + 1
                    ))
                })?;
                grid.words[instrument][step] = cell.raw_u32().ok_or_else(|| {
                    Error::invalid(format!(
                        "{column:?} step {}: raw value {:?} is not a u32",
                        step + 1,
                        cell.raw
                    ))
                })?;
            }
        }
        Ok(grid)
    }

    /// One step word, or `None` if the instrument/step is out of range.
    pub fn word(&self, instrument: usize, step: usize) -> Option<u32> {
        self.words.get(instrument)?.get(step).copied()
    }

    /// One instrument's 16 words, or `None` if out of range.
    pub fn instrument(&self, instrument: usize) -> Option<&[u32; STEP_COUNT]> {
        self.words.get(instrument)
    }
}
