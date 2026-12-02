//! Decoding of the fixed-width, space/NUL padded ASCII names used in records.

/// Decode a fixed-width name field.
///
/// Bytes up to the first NUL are interpreted as UTF-8 (lossily), then trailing
/// spaces are removed. Interior spaces are preserved. Both padding styles
/// occur in the data: pattern names are space padded and exported user-tone
/// names are NUL padded.
pub fn decode_name(bytes: &[u8]) -> String {
    let end = bytes
        .iter()
        .position(|&byte| byte == 0)
        .unwrap_or(bytes.len());
    String::from_utf8_lossy(&bytes[..end])
        .trim_end_matches(' ')
        .to_string()
}

/// Encode a name into a fixed 16-byte, space-padded field, truncating longer
/// names. Non-ASCII text is replaced by `?` so records stay representable.
pub fn encode_name(name: &str) -> [u8; 16] {
    let mut out = [b' '; 16];
    for (slot, byte) in out.iter_mut().zip(name.bytes()) {
        *slot = if byte.is_ascii() { byte } else { b'?' };
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn trims_only_padding() {
        assert_eq!(decode_name(b"Gam Groover     "), "Gam Groover");
        assert_eq!(decode_name(b"909 Ghetto Jack "), "909 Ghetto Jack");
        assert_eq!(decode_name(b"DEFAULT\0\0\0\0"), "DEFAULT");
        assert_eq!(decode_name(b"----            "), "----");
    }

    #[test]
    fn encodes_and_pads() {
        assert_eq!(&encode_name("909 Ghetto Jack")[..16], b"909 Ghetto Jack ");
        assert_eq!(
            &encode_name("a name that is much too long")[..16],
            b"a name that is m"
        );
    }
}
