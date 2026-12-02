//! Debug-menu parameter dumps in TSV form.
//!
//! The unit writes one TSV per object type (TONE, KIT, PATTERN). The first line
//! is a header of `GROUP:Name` column names, each following line is one object,
//! and a cell carries the display value with the raw value in parentheses when
//! the two differ:
//!
//! ```text
//! CMN:Tempo    CMN:Number       CMN:Scale
//! 142.0 (1420) 004: 909 Ghetto  16th (2)
//! ```
//!
//! Header names repeat heavily (`VAR_A:INST01 PTN` appears once per step, 16
//! times; `CMN:Inst Scale RC` twice). Columns are therefore addressed by index
//! and [`Table::column_indices`] returns every position for a name.

use std::path::Path;

use crate::error::{Error, Result};

/// One parsed cell: the display text and the raw value in parentheses.
///
/// When a cell has no `(raw)` suffix both fields hold the same text.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Cell {
    /// Display text, e.g. `"142.0"` or `"BD"`.
    pub display: String,
    /// Raw text originally inside the parentheses, e.g. `"1420"` or `"1"`.
    pub raw: String,
}

impl Cell {
    /// Parse `raw` as an unsigned 32-bit integer (decimal or `0x` hex).
    pub fn raw_u32(&self) -> Option<u32> {
        let text = self.raw.trim();
        if let Some(hex) = text.strip_prefix("0x").or_else(|| text.strip_prefix("0X")) {
            u32::from_str_radix(hex, 16).ok()
        } else {
            text.parse().ok()
        }
    }

    /// Parse `raw` as a signed 64-bit integer (decimal only).
    pub fn raw_i64(&self) -> Option<i64> {
        self.raw.trim().parse().ok()
    }
}

/// Split a cell into display and raw parts.
///
/// The raw value is recognised only as a trailing `" (value)"` group; this
/// keeps display text such as `0.0dB` or `BD` intact.
pub fn parse_cell(field: &str) -> Cell {
    let field = field.strip_suffix('\r').unwrap_or(field);
    if field.ends_with(')') {
        if let Some(open) = field.rfind(" (") {
            let raw = &field[open + 2..field.len() - 1];
            if !raw.is_empty() && !raw.contains('(') && !raw.contains(')') {
                return Cell {
                    display: field[..open].to_string(),
                    raw: raw.to_string(),
                };
            }
        }
    }
    Cell {
        display: field.to_string(),
        raw: field.to_string(),
    }
}

/// One data row. Cells are positional, matching [`Table::columns`].
#[derive(Debug, Clone)]
pub struct Row {
    cells: Vec<Cell>,
}

impl Row {
    /// All cells in column order.
    pub fn cells(&self) -> &[Cell] {
        &self.cells
    }

    /// Borrow a cell by column index.
    pub fn cell(&self, index: usize) -> Option<&Cell> {
        self.cells.get(index)
    }

    /// Number of cells (equal to the table's column count).
    pub fn len(&self) -> usize {
        self.cells.len()
    }

    /// Whether the row has no cells.
    pub fn is_empty(&self) -> bool {
        self.cells.is_empty()
    }
}

/// A parsed TSV dump: the column header plus all data rows.
#[derive(Debug, Clone)]
pub struct Table {
    columns: Vec<String>,
    rows: Vec<Row>,
}

impl Table {
    /// Parse TSV text. Both LF and CRLF line endings are accepted; blank lines
    /// (including the trailing one after the final newline) are ignored.
    pub fn parse_str(text: &str) -> Result<Self> {
        let mut lines = text.split('\n');
        let header_line = lines
            .next()
            .ok_or_else(|| Error::invalid("empty TSV input"))?;
        let header_line = header_line.strip_suffix('\r').unwrap_or(header_line);
        if header_line.is_empty() {
            return Err(Error::invalid("empty TSV header"));
        }

        let mut columns: Vec<String> = header_line.split('\t').map(str::to_string).collect();
        // Tolerate a UTF-8 byte-order mark in front of the first header name.
        if let Some(first) = columns.first_mut() {
            if let Some(rest) = first.strip_prefix('\u{feff}') {
                *first = rest.to_string();
            }
        }

        let mut rows = Vec::new();
        for (line_index, line) in lines.enumerate() {
            let line = line.strip_suffix('\r').unwrap_or(line);
            if line.is_empty() {
                continue;
            }
            let fields: Vec<&str> = line.split('\t').collect();
            if fields.len() != columns.len() {
                return Err(Error::invalid(format!(
                    "row {}: found {} columns, expected {}",
                    line_index + 2,
                    fields.len(),
                    columns.len()
                )));
            }
            rows.push(Row {
                cells: fields.into_iter().map(parse_cell).collect(),
            });
        }

        Ok(Self { columns, rows })
    }

    /// Read and parse a TSV file.
    pub fn parse_file(path: impl AsRef<Path>) -> Result<Self> {
        let text = std::fs::read_to_string(path)?;
        Self::parse_str(&text)
    }

    /// Header column names, in file order.
    pub fn columns(&self) -> &[String] {
        &self.columns
    }

    /// Data rows, in file order.
    pub fn rows(&self) -> &[Row] {
        &self.rows
    }

    /// Borrow a data row by index.
    pub fn row(&self, index: usize) -> Option<&Row> {
        self.rows.get(index)
    }

    /// Index of the first column named `name`.
    pub fn column_index(&self, name: &str) -> Option<usize> {
        self.column_indices(name).next()
    }

    /// Every index whose column is named `name`, in order.
    pub fn column_indices<'a>(&'a self, name: &'a str) -> impl Iterator<Item = usize> + 'a {
        self.columns
            .iter()
            .enumerate()
            .filter(move |(_, column)| column.as_str() == name)
            .map(|(index, _)| index)
    }

    /// Borrow a cell by row and column index.
    pub fn cell(&self, row: usize, column: usize) -> Option<&Cell> {
        self.rows.get(row)?.cell(column)
    }

    /// Iterate over `(column name, cell)` pairs for one row.
    ///
    /// Duplicate column names appear once per occurrence, each with its own
    /// cell, so the pairing is always positional.
    pub fn named_cells<'a>(
        &'a self,
        row: usize,
    ) -> Option<impl Iterator<Item = (&'a str, &'a Cell)> + 'a> {
        let row = self.rows.get(row)?;
        Some(
            self.columns
                .iter()
                .map(String::as_str)
                .zip(row.cells.iter()),
        )
    }

    /// Borrow the first cell in `row` whose column is named `name`.
    pub fn cell_by_name(&self, row: usize, name: &str) -> Option<&Cell> {
        let column = self.column_index(name)?;
        self.cell(row, column)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splits_display_and_raw() {
        assert_eq!(
            parse_cell("142.0 (1420)"),
            Cell {
                display: "142.0".into(),
                raw: "1420".into()
            }
        );
        assert_eq!(
            parse_cell("BD (1)"),
            Cell {
                display: "BD".into(),
                raw: "1".into()
            }
        );
        assert_eq!(
            parse_cell("0x00000050"),
            Cell {
                display: "0x00000050".into(),
                raw: "0x00000050".into()
            }
        );
        // A display value may itself contain parentheses; only the trailing
        // group is treated as raw.
        assert_eq!(
            parse_cell("A (B) (2)"),
            Cell {
                display: "A (B)".into(),
                raw: "2".into()
            }
        );
    }

    #[test]
    fn parses_crlf_and_duplicate_columns() {
        let table = Table::parse_str("A\tB\tA\r\n1 (2)\t3\tx\r\n").unwrap();
        assert_eq!(table.columns(), &["A", "B", "A"]);
        assert_eq!(table.rows().len(), 1);
        assert_eq!(table.column_indices("A").collect::<Vec<_>>(), vec![0, 2]);
        assert_eq!(table.cell(0, 0).unwrap().raw, "2");
        assert_eq!(table.cell(0, 1).unwrap().display, "3");
        assert_eq!(table.cell(0, 2).unwrap().display, "x");

        let named: Vec<(&str, &str, &str)> = table
            .named_cells(0)
            .unwrap()
            .map(|(name, cell)| (name, cell.raw.as_str(), cell.display.as_str()))
            .collect();
        assert_eq!(
            named,
            vec![("A", "2", "1"), ("B", "3", "3"), ("A", "x", "x")]
        );
    }

    #[test]
    fn rejects_ragged_rows() {
        let err = Table::parse_str("A\tB\n1\n").unwrap_err();
        assert!(err.to_string().contains("expected 2"));
    }
}
