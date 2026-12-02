//! BYO tests (`make test-byo`) against gitignored user fixtures under `local/` at the repo root.
//!
//! Every test skips (prints the reason and passes) when its fixture is absent,
//! so the crate still builds and tests on a checkout without user data.

use std::path::{Path, PathBuf};

use tr8s_core::container::Container;
use tr8s_core::model::{StepGrid, INSTRUMENT_COUNT, PATTERN_RECORD_LEN, STEP_COUNT};
use tr8s_core::t8p::T8p;
use tr8s_core::tsv::Table;

const T8P_FIXTURE: &str = "local/exported/pattern/tr8s_ptn.t8p";
const TR8S_FIXTURE: &str = "local/decrypted/init_param_v300.tr8s";
const TONE_TSV: &str = "local/exported/dump/TONE/tr8s_tone.tsv";
const KIT_TSV: &str = "local/exported/dump/KIT/tr8s_kit.tsv";
const PATTERN_TSV: &str = "local/exported/dump/PATTERN/1r8s_ptn.tsv";

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..")
}

fn read_fixture(relative: &str, test: &str) -> Option<Vec<u8>> {
    let path = repo_root().join(relative);
    match std::fs::read(&path) {
        Ok(bytes) => Some(bytes),
        Err(error) => {
            eprintln!(
                "SKIP {test}: cannot read fixture {} ({error})",
                path.display()
            );
            None
        }
    }
}

fn text_fixture(relative: &str, test: &str) -> Option<String> {
    let path = repo_root().join(relative);
    match std::fs::read_to_string(&path) {
        Ok(text) => Some(text),
        Err(error) => {
            eprintln!(
                "SKIP {test}: cannot read fixture {} ({error})",
                path.display()
            );
            None
        }
    }
}

#[test]
fn t8p_sections_counts_and_roundtrip() {
    let Some(bytes) = read_fixture(T8P_FIXTURE, "t8p_sections_counts_and_roundtrip") else {
        return;
    };
    let export = T8p::parse(&bytes).expect("parse T8P fixture");

    assert_eq!(export.header.magic(), *b"T8P ");
    assert_eq!(export.header.count() as usize, 6);
    assert_eq!(export.sections.len(), 6);
    let tags: Vec<&str> = export.sections.iter().map(|s| s.tag_name()).collect();
    assert_eq!(tags, ["NAME", "PTN", "KIT", "TONE", "PCMT", "WAVE"]);

    assert_eq!(export.section("NAME").unwrap().record_count(), Some(23));
    assert_eq!(export.section("PTN").unwrap().record_count(), Some(23));
    assert_eq!(export.section("KIT").unwrap().record_count(), Some(19));
    assert_eq!(export.section("TONE").unwrap().record_count(), Some(39));
    assert_eq!(export.section("PCMT").unwrap().record_count(), Some(39));
    assert_eq!(export.wave_blocks().unwrap().len(), 39);

    // WAVE is the one section whose data CRC is not recorded.
    assert_eq!(export.section("WAVE").unwrap().data_crc_ok(), None);

    let integrity = export.verify();
    assert!(
        integrity.header_entries_ok,
        "header 0x38 (entries CRC) mismatch"
    );
    assert!(integrity.header_self_ok, "header 0x3C (self CRC) mismatch");
    assert!(integrity.all_ok(), "{integrity:#?}");
    for section in &export.sections {
        assert!(
            section.entry_crc_ok(),
            "{} entry self-CRC mismatch",
            section.tag_name()
        );
        if let Some(ok) = section.data_crc_ok() {
            assert!(ok, "{} data CRC mismatch", section.tag_name());
        }
    }

    assert_eq!(
        export.to_bytes(),
        bytes,
        "T8P serialization must be byte-identical to the fixture"
    );
}

#[test]
fn t8p_pattern_one_fields() {
    let Some(bytes) = read_fixture(T8P_FIXTURE, "t8p_pattern_one_fields") else {
        return;
    };
    let export = T8p::parse(&bytes).expect("parse T8P fixture");
    let patterns = export.patterns().expect("typed T8P patterns");
    assert_eq!(patterns.len(), 23);

    let first = &patterns[0];
    assert_eq!(first.name(), "909 Ghetto Jack");
    assert_eq!(first.tempo_x10(), 1420);
    assert_eq!(first.tempo_bpm(), 142.0);
    assert_eq!(first.kit(), 1);
    assert_eq!(first.variation_mask(), 0x03);
    assert_eq!(first.variation_letters(), "AB------");
    assert!(!first.motion());
    assert_eq!(first.record().len(), PATTERN_RECORD_LEN);

    let block = first.variation_block(0).expect("variation A block");
    assert_eq!(block.label(), "A");
    assert_eq!(block.default_step_words()[0], 0x50);
    assert!(block.event_words().any(|word| word != 0));
    assert_eq!(first.variation_blocks().count(), 10);
}

#[test]
fn tr8s_sections_roundtrip_and_crcs() {
    let Some(bytes) = read_fixture(TR8S_FIXTURE, "tr8s_sections_roundtrip_and_crcs") else {
        return;
    };
    let container = Container::parse(&bytes).expect("parse .tr8s fixture");

    assert_eq!(container.header.magic(), *b"TR8S");
    assert_eq!(container.header.count() as usize, 5);
    assert_eq!(container.sections.len(), 5);
    let tags: Vec<&str> = container.sections.iter().map(|s| s.tag_name()).collect();
    assert_eq!(tags, ["SYS", "PTN", "KIT", "TONE", "PCMT"]);

    assert_eq!(container.section("SYS").unwrap().record_count(), Some(1));
    assert_eq!(container.section("PTN").unwrap().record_count(), Some(128));
    assert_eq!(container.section("KIT").unwrap().record_count(), Some(128));
    assert_eq!(
        container.section("TONE").unwrap().record_count(),
        Some(1024)
    );
    assert_eq!(
        container.section("PCMT").unwrap().record_count(),
        Some(1024)
    );

    let integrity = container.verify();
    assert!(integrity.header_entries_ok, "header entries CRC mismatch");
    assert!(integrity.header_self_ok, "header self CRC mismatch");
    assert!(integrity.all_ok(), "{integrity:#?}");
    for section in &container.sections {
        assert!(
            section.entry_crc_ok(),
            "{} entry self-CRC mismatch",
            section.tag_name()
        );
        assert_eq!(
            section.data_crc_ok(),
            Some(true),
            "{} data CRC mismatch",
            section.tag_name()
        );
    }

    assert_eq!(
        container.to_bytes(),
        bytes,
        ".tr8s serialization must be byte-identical to the fixture"
    );
}

#[test]
fn tr8s_typed_models() {
    let Some(bytes) = read_fixture(TR8S_FIXTURE, "tr8s_typed_models") else {
        return;
    };
    let container = Container::parse(&bytes).expect("parse .tr8s fixture");

    let patterns = container.patterns().expect("typed patterns");
    assert_eq!(patterns.len(), 128);
    let first = &patterns[0];
    assert_eq!(first.name(), "Gam Groover");
    assert_eq!(first.tempo_x10(), 1630);
    assert_eq!(first.kit(), 119);
    assert_eq!(first.variation_letters(), "ABCD----");
    assert!(first.motion());

    let kits = container.kits().expect("typed kits");
    assert_eq!(kits.len(), 128);
    assert_eq!(kits[0].name(), "TR-808");

    let tones = container.tones().expect("typed tones");
    assert_eq!(tones.len(), 1024);
    assert_eq!(tones[0].name(), "808 Bass1");
    assert_eq!(tones[0].category_word(), 0x0101);
    assert_eq!(tones[0].category(), 1);
}

#[test]
fn exported_tones_use_0x200_category_word() {
    let Some(bytes) = read_fixture(T8P_FIXTURE, "exported_tones_use_0x200_category_word") else {
        return;
    };
    let export = T8p::parse(&bytes).expect("parse T8P fixture");
    let tones = export.tones().expect("typed tones");
    assert_eq!(tones.len(), 39);
    assert_eq!(tones[0].name(), "DEFAULT");
    assert_eq!(tones[0].category_word(), 0x0214);
    assert_eq!(tones[0].category(), 0x14);
}

#[test]
fn tsv_structural_counts_and_cells() {
    let Some(tone_text) = text_fixture(TONE_TSV, "tsv_structural_counts_and_cells") else {
        return;
    };
    let Some(kit_text) = text_fixture(KIT_TSV, "tsv_structural_counts_and_cells") else {
        return;
    };
    let Some(pattern_text) = text_fixture(PATTERN_TSV, "tsv_structural_counts_and_cells") else {
        return;
    };

    let tone = Table::parse_str(&tone_text).expect("parse TONE TSV");
    assert_eq!(tone.columns().len(), 19);
    assert_eq!(tone.rows().len(), 1024);

    let kit = Table::parse_str(&kit_text).expect("parse KIT TSV");
    assert_eq!(kit.columns().len(), 948);
    assert_eq!(kit.rows().len(), 128);
    assert_eq!(
        kit.cell(0, kit.column_index("CMN:Level").unwrap())
            .unwrap()
            .display,
        "0.0dB"
    );

    let pattern = Table::parse_str(&pattern_text).expect("parse PATTERN TSV");
    assert_eq!(pattern.columns().len(), 4117);
    assert_eq!(pattern.rows().len(), 128);

    let tempo_column = pattern.column_index("CMN:Tempo").expect("tempo column");
    let row = pattern.row(0).expect("first pattern row");
    let tempo = row.cell(tempo_column).expect("tempo cell");
    assert_eq!(tempo.display, "142.0");
    assert_eq!(tempo.raw, "1420");
    assert_eq!(tempo.raw_u32(), Some(1420));
    assert_eq!(row.cell(1).unwrap().display, "909 Ghetto Jack ");

    // Duplicate names are resolved by index: 16 step columns per instrument,
    // and a genuinely repeated CMN column.
    let step_columns: Vec<usize> = pattern.column_indices("VAR_A:INST01 PTN").collect();
    assert_eq!(step_columns.len(), 16);
    assert_eq!(pattern.cell(0, step_columns[0]).unwrap().raw, "0x00000050");
    assert_eq!(pattern.cell(0, step_columns[1]).unwrap().raw, "0x00000000");
    assert_eq!(pattern.column_indices("CMN:Inst Scale RC").count(), 2);
}

#[test]
fn tsv_step_grid() {
    let Some(pattern_text) = text_fixture(PATTERN_TSV, "tsv_step_grid") else {
        return;
    };
    let pattern = Table::parse_str(&pattern_text).expect("parse PATTERN TSV");

    let grid = StepGrid::from_pattern_row(&pattern, 0, 0).expect("VAR_A step grid");
    assert_eq!(grid.word(0, 0), Some(0x50));
    assert_eq!(grid.word(0, 1), Some(0));
    assert_eq!(
        grid.instrument(INSTRUMENT_COUNT - 1)
            .map(|words| words.len()),
        Some(STEP_COUNT)
    );
    assert!(grid
        .words
        .iter()
        .any(|instrument| instrument.iter().any(|&word| word != 0)));

    // FILL1/FILL2 are variations 8/9 in the working block numbering.
    let fill = StepGrid::from_pattern_row(&pattern, 0, 8).expect("FILL1 step grid");
    assert_eq!(StepGrid::variation_prefix(8), Some("FILL1"));
    assert_eq!(fill.words.len(), INSTRUMENT_COUNT);
    assert!(StepGrid::from_pattern_row(&pattern, 0, 10).is_err());
}

#[test]
fn rejects_non_tr8s_input() {
    let error = Container::parse(&[0u8; 0x40]).unwrap_err();
    assert!(matches!(error, tr8s_core::Error::BadMagic { .. }));
}
