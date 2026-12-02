//! Crate-wide error type.

use std::fmt;

/// Result alias used throughout the crate.
pub type Result<T> = std::result::Result<T, Error>;

/// Things that can go wrong while parsing or writing a TR-8S file.
#[derive(Debug)]
pub enum Error {
    /// An operating-system I/O failure (typically from `std::fs`).
    Io(std::io::Error),
    /// A container's leading four bytes were not the expected magic.
    BadMagic {
        /// Magic the parser required (`b"TR8S"` or `b"T8P "`).
        expected: [u8; 4],
        /// Magic actually found in the file.
        found: [u8; 4],
    },
    /// A structure claimed more bytes than the input contains.
    Truncated {
        /// Human-readable description of what was being read.
        context: &'static str,
        /// Byte offset the structure would have ended at.
        need: usize,
        /// Number of bytes actually available.
        have: usize,
    },
    /// Structurally invalid data (bad tag, non-divisible section, bad cell...).
    Invalid(String),
}

impl Error {
    /// Build an [`Error::Invalid`] from any displayable message.
    pub fn invalid(message: impl Into<String>) -> Self {
        Error::Invalid(message.into())
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::Io(err) => write!(f, "I/O error: {err}"),
            Error::BadMagic { expected, found } => write!(
                f,
                "bad magic: expected {:?}, found {:?}",
                String::from_utf8_lossy(expected),
                String::from_utf8_lossy(found)
            ),
            Error::Truncated {
                context,
                need,
                have,
            } => write!(
                f,
                "truncated {context}: need {need} bytes, input has {have}"
            ),
            Error::Invalid(message) => f.write_str(message),
        }
    }
}

impl std::error::Error for Error {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Error::Io(err) => Some(err),
            _ => None,
        }
    }
}

impl From<std::io::Error> for Error {
    fn from(err: std::io::Error) -> Self {
        Error::Io(err)
    }
}
