//! Finds the main image in a file someone opens.

const LARGEST: usize = 32 << 20;
/// A rough guard against opening the wrong file, not a limit of the hardware. The Construct OS takes under 1 MB, and
/// v3.00 two and a half.
const SMALLEST: usize = 512 << 10;

/// The main image in `file`: the whole file, or the App1_Main block of an update as
/// libre-tr8s and The Construct OS publish them. The error says what is wrong with the file.
pub fn image(file: Vec<u8>) -> Result<Vec<u8>, &'static str> {
    const NOT_FIRMWARE: &str = "it isn't a TR-8S main image";
    if file.len() > LARGEST {
        return Err(NOT_FIRMWARE);
    }
    // An update is a tar of one file, which starts with the block's header.
    let update = file.get(257..262) == Some(b"ustar") && file[512..].starts_with(b"App1_Main\0");
    let image = if update {
        let block = &file[512..];
        let len = block.get(0x44..0x48).map(|l| u32::from_le_bytes(l.try_into().unwrap()) as usize);
        len.and_then(|len| block.get(0x60..)?.get(..len)).ok_or("the update is cut short")?.to_vec()
    } else {
        file
    };
    // Every main image names itself.
    let named = |name: &[u8]| image.windows(name.len()).any(|w| w == name);
    match () {
        _ if image.len() >= SMALLEST && (named(b"TR-8S") || named(b"libre-tr8s")) => Ok(image),
        _ if update => Err("this kind of update can't be run; open a main image instead"),
        _ => Err(NOT_FIRMWARE),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn update(name: &[u8]) -> Vec<u8> {
        let mut file = vec![0; 512 + 0x60 + (1 << 20)];
        file[257..262].copy_from_slice(b"ustar");
        file[512..521].copy_from_slice(b"App1_Main");
        file[512 + 0x44..512 + 0x48].copy_from_slice(&(1u32 << 20).to_le_bytes());
        file[512 + 0x60..512 + 0x60 + name.len()].copy_from_slice(name);
        // What follows the image isn't part of it.
        file.extend([9; 64]);
        file
    }

    #[test]
    fn an_image_is_found_alone_or_in_an_update() {
        let found = image(update(b"libre-tr8s")).unwrap();
        assert_eq!((found.len(), &found[..10]), (1 << 20, &b"libre-tr8s"[..]));
        assert_eq!(image(found.clone()), Ok(found));
    }

    #[test]
    fn other_files_are_refused() {
        assert!(image(vec![]).unwrap_err().contains("isn't a TR-8S main image"));
        assert!(image(vec![0; 2 << 20]).unwrap_err().contains("isn't a TR-8S main image"));
        assert!(image(update(b"nonsense")).unwrap_err().contains("kind of update"));
        let mut short = update(b"libre-tr8s");
        short.truncate(5000);
        assert!(image(short).unwrap_err().contains("cut short"));
        let mut short = update(b"");
        short.truncate(530);
        assert!(image(short).unwrap_err().contains("cut short"));
    }
}
