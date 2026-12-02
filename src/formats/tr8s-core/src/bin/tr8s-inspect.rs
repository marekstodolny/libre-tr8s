//! `tr8s-inspect` — print sections, checksums, patterns and object counts.
//!
//! ```text
//! tr8s-inspect FILE [MAX_PATTERNS]
//! ```
//!
//! The magic decides the format: `TR8S` (internal `.tr8s` container) or
//! `T8P ` (export). With no `MAX_PATTERNS`, all patterns are listed.

use std::process::ExitCode;

use tr8s_core::container::Container;
use tr8s_core::model::{Kit, Pattern, Tone};
use tr8s_core::section::{Integrity, Section, ENTRY_LEN};
use tr8s_core::t8p::T8p;
use tr8s_core::{Error, Result, HEADER_LEN};

fn main() -> ExitCode {
    let mut args = std::env::args().skip(1);
    let Some(path) = args.next() else {
        eprintln!("usage: tr8s-inspect FILE [MAX_PATTERNS]");
        return ExitCode::from(2);
    };
    let max_patterns = match args.next() {
        None => usize::MAX,
        Some(text) => match text.parse::<usize>() {
            Ok(value) => value,
            Err(_) => {
                eprintln!("tr8s-inspect: invalid MAX_PATTERNS {text:?}");
                return ExitCode::from(2);
            }
        },
    };

    match inspect(&path, max_patterns) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("tr8s-inspect: {error}");
            ExitCode::FAILURE
        }
    }
}

fn inspect(path: &str, max_patterns: usize) -> Result<()> {
    let bytes = std::fs::read(path)?;
    let magic = bytes
        .get(..4)
        .ok_or_else(|| Error::invalid("file is shorter than 4 bytes"))?;
    if magic == b"TR8S" {
        inspect_tr8s(path, &bytes, max_patterns)
    } else if magic == b"T8P " {
        inspect_t8p(path, &bytes, max_patterns)
    } else {
        Err(Error::invalid(format!(
            "{path} is neither a TR8S container nor a T8P export (magic {magic:02x?})"
        )))
    }
}

fn inspect_tr8s(path: &str, bytes: &[u8], max_patterns: usize) -> Result<()> {
    let container = Container::parse(bytes)?;
    println!("file: {path} ({} bytes)", bytes.len());
    println!(
        "container: TR8S  sections {}  name {:?}",
        container.sections.len(),
        container.header.name()
    );

    let integrity = container.verify();
    print_integrity(&integrity);
    print_sections(&container.sections, &integrity);

    let patterns = container.patterns()?;
    let kits = container.kits()?;
    let tones = container.tones()?;
    print_patterns(&patterns, max_patterns);
    print_object_counts(&kits, &tones);
    Ok(())
}

fn inspect_t8p(path: &str, bytes: &[u8], max_patterns: usize) -> Result<()> {
    let export = T8p::parse(bytes)?;
    println!("file: {path} ({} bytes)", bytes.len());
    println!(
        "container: T8P   sections {}  name {:?}",
        export.sections.len(),
        export.header.name()
    );

    let integrity = export.verify();
    print_integrity(&integrity);
    print_sections(&export.sections, &integrity);

    let patterns = export.patterns()?;
    let kits = export.kits()?;
    let tones = export.tones()?;
    print_patterns(&patterns, max_patterns);
    print_object_counts(&kits, &tones);

    let blocks = export.wave_blocks()?;
    let wave_bytes = export
        .section("WAVE")
        .map(|section| section.data.len())
        .unwrap_or(0);
    let payload: usize = blocks.iter().map(|block| block.payload.len()).sum();
    println!(
        "\nWAVE: {} SMPL blocks, {} bytes ({} payload, {:.2} MiB)",
        blocks.len(),
        wave_bytes,
        payload,
        payload as f64 / (1024.0 * 1024.0)
    );
    for (index, block) in blocks.iter().take(3).enumerate() {
        println!(
            "  #{:<3} @0x{:06x}  alloc 0x{:<8x}  uid {:02x?}",
            index + 1,
            block.offset,
            block.alloc,
            block.uid
        );
    }
    if blocks.len() > 3 {
        println!("  ... {} more blocks", blocks.len() - 3);
    }
    Ok(())
}

fn print_integrity(integrity: &Integrity) {
    println!(
        "header: entries CRC {}  self CRC {}",
        ok_label(integrity.header_entries_ok),
        ok_label(integrity.header_self_ok)
    );
}

fn print_sections(sections: &[Section], integrity: &Integrity) {
    println!(
        "  {:<5} {:>9} {:>10} {:>8} {:>6}  {:<8} {:<6}",
        "tag", "offset", "size", "stride", "count", "data-crc", "entry-crc"
    );
    let mut offset = HEADER_LEN;
    for (section, status) in sections.iter().zip(&integrity.sections) {
        let count = match section.record_count() {
            Some(count) => count.to_string(),
            None => "-".to_string(),
        };
        println!(
            "  {:<5} 0x{:06x} 0x{:08x} 0x{:<6x} {:>6}  {:<8} {:<6}",
            section.tag_name(),
            offset,
            section.data.len(),
            section.stride,
            count,
            crc_label(status.data_crc_ok),
            ok_label(status.entry_crc_ok)
        );
        offset += ENTRY_LEN + section.data.len();
    }
    println!("  sections end at 0x{offset:x}");
}

fn print_patterns(patterns: &[Pattern], max_patterns: usize) {
    println!("\npatterns: {}", patterns.len());
    if patterns.is_empty() {
        return;
    }
    println!(
        "  {:>3}  {:<16}  {:<8}  {:>6}  {:>3}  motion",
        "#", "name", "variations", "BPM", "kit"
    );
    for (index, pattern) in patterns.iter().take(max_patterns).enumerate() {
        println!(
            "  {:>3}  {:<16}  {:<8}  {:>6.1}  {:>3}  {}",
            index + 1,
            pattern.name(),
            pattern.variation_letters(),
            pattern.tempo_bpm(),
            pattern.kit(),
            if pattern.motion() { "ON" } else { "--" }
        );
    }
    if patterns.len() > max_patterns {
        println!("  ... {} more patterns", patterns.len() - max_patterns);
    }
}

fn print_object_counts(kits: &[Kit], tones: &[Tone]) {
    println!(
        "\nkits: {} ({} named)",
        kits.len(),
        kits.iter().filter(|kit| !kit.name().is_empty()).count()
    );
    println!(
        "tones: {} ({} named)",
        tones.len(),
        tones.iter().filter(|tone| !tone.name().is_empty()).count()
    );

    let kit_names: Vec<String> = kits
        .iter()
        .filter(|kit| !kit.name().is_empty())
        .take(6)
        .map(Kit::name)
        .collect();
    if !kit_names.is_empty() {
        println!("  first kits:  {}", kit_names.join(", "));
    }
    let tone_names: Vec<String> = tones
        .iter()
        .filter(|tone| !tone.name().is_empty())
        .take(6)
        .map(Tone::name)
        .collect();
    if !tone_names.is_empty() {
        println!("  first tones: {}", tone_names.join(", "));
    }
}

fn ok_label(ok: bool) -> &'static str {
    if ok {
        "OK"
    } else {
        "BAD"
    }
}

fn crc_label(ok: Option<bool>) -> &'static str {
    match ok {
        Some(true) => "OK",
        Some(false) => "BAD",
        None => "n/a",
    }
}
