//! What agents can do. Each tool goes the way a button or a menu item goes, so the same rules hold.
//!
//! Three things are left out on purpose: the Mac's microphone, which only the user may turn on; writing over
//! files that exist; and the switch that lets agents in.

use super::Door;
use crate::engine::{Command, Frame, Slot, Take, bytes};
use crate::hands::{By, PAD};
use crate::input::Plug;
use crate::{App, BLANK_CARD, lcd, log, sound, usb_device};
use rune::ColorScheme;
use serde_json::{Map, Value, json};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::mpsc::channel;
use std::time::{Duration, Instant};
use tr8s_emu::bus::RAM;
use tr8s_emu::front::{self, Led};

/// Device milliseconds between the parts of a chord, after a press, and before the panel is read. The firmware
/// looks at SHIFT and CLEAR only now and then.
const CHORD: u64 = 30;
const TAP: u64 = 60;
const AFTER: u64 = 100;
const SETTLE: u64 = 250;
/// The longest a single call may wait in all.
const LONGEST: u64 = 60_000;
const MOST_STEPS: usize = 500;
const MOST_READ: u64 = 4096;
const MOST_MIDI: usize = 1024;
const MOST_LOG: usize = 32 << 10;

const GUIDES: [(&str, &str, &str); 6] = [
    ("combinations", "every function that takes two buttons together, from Roland's manual", include_str!("../../../docs/key-combinations.md")),
    ("emulator", "what the emulator does and doesn't do, saving, SD card, USB", include_str!("../../../README.md")),
    ("app", "the window, its settings and its files", include_str!("../../README.md")),
    ("music-programs", "sound to and from a music program over USB", include_str!("../../../docs/usb-sound.md")),
    ("agents", "how the user sets up agents, and what they may do", include_str!("../../../docs/agents.md")),
    ("known-issues", "what looks wrong and isn't", include_str!("../../../docs/known-issues.md")),
];

const KNOBS: [(&str, u8); 10] = [
    ("ACCENT LEVEL", front::K_ACCENT),
    ("EXT IN", front::K_EXT_IN),
    ("VOLUME", front::K_VOLUME),
    ("REVERB LEVEL", front::K_REVERB),
    ("DELAY LEVEL", front::K_DELAY_LEVEL),
    ("DELAY TIME", front::K_DELAY_TIME),
    ("DELAY FEEDBACK", front::K_DELAY_FEEDBACK),
    ("MASTER FX CTRL", front::K_MASTER_FX),
    ("SHUFFLE", front::K_SHUFFLE),
    ("AUTO FILL IN", front::K_FILL_IN),
];
const LANE: [&str; 4] = ["LEVEL", "CTRL", "DECAY", "TUNE"];

// ---- What there is ---------------------------------------------------------------------------

pub fn list() -> Value {
    let guides: Vec<_> = GUIDES.iter().map(|g| g.0).collect();
    let about_guides = GUIDES.map(|(name, about, _)| format!("`{name}`: {about}")).join("; ");
    let buttons = json!({ "anyOf": [{ "type": "string" }, { "type": "array", "items": { "type": "string" }, "minItems": 1 }] });
    let tool = |name: &str, title: &str, about: String, properties: Value, required: &[&str], reads: bool, loses: bool| {
        json!({
            "name": name,
            "title": title,
            "description": about,
            "inputSchema": { "type": "object", "properties": properties, "required": required, "additionalProperties": false },
            "annotations": { "readOnlyHint": reads, "destructiveHint": loses, "openWorldHint": false },
        })
    };
    json!([
        tool("status", "Read the emulator's status", "What is running and from which files, whether it keeps up, whether changes are saved, what is plugged in, and the settings. `ms` is the device's own time since its start.".into(), json!({}), &[], true, false),
        tool("read_panel", "Read the front panel", "The screen, the tempo display, every light that is on (steps and faders with their colour), every knob and fader, and the buttons that are down. A blinking light may be missing at this moment: read again if one matters.".into(), json!({}), &[], true, false),
        tool(
            "operate",
            "Press buttons and turn knobs",
            "Carries out steps in order, in the device's own time, and returns the screen and the lights after them. Nothing is done if a step isn't understood.\n\
             Each step is one of:\n\
             {\"press\": \"KIT\"} or, together, {\"press\": [\"SHIFT\", \"KIT\"]}; \"ms\" for how long, 60 if left out. Some functions need a long press, of 1000 or so.\n\
             {\"hold\": \"SHIFT\"} keeps a button down until {\"release\": \"SHIFT\"} or {\"release\": \"all\"}, also between calls.\n\
             {\"turn\": \"VALUE\", \"by\": -3} turns VALUE or TEMPO.\n\
             {\"set\": \"BD LEVEL\", \"to\": 200} moves a knob or fader, 0 to 255.\n\
             {\"pad\": 160} hits the trigger pad, 1 to 255; \"ms\" for how long.\n\
             {\"wait\": 500} lets milliseconds pass.\n\
             {\"wait_for\": \"Completed!\", \"timeout\": 5000} waits until the screen shows that text.\n\
             Buttons: 1 to 16 (the steps), A to H (the variations), BD SD LT MT HT RS HC CH OH CC RC (the tracks), ACCENT, START (also stops), MUTE, MANUAL TRIG, AUTO FILL IN, MASTER FX, UTILITY, COPY, CTRL SELECT, SAMPLE, INST, KIT, ENTER, WRITE, PTN SELECT, TR-REC, MOTION REC, MOTION ON, SUB, LAST, INST PLAY, INST REC, SHIFT, CLEAR.\n\
             Knobs: LEVEL, CTRL, DECAY and TUNE of each track, as in BD TUNE; ACCENT LEVEL, EXT IN, VOLUME, REVERB LEVEL, DELAY LEVEL, DELAY TIME, DELAY FEEDBACK, MASTER FX CTRL, SHUFFLE; and the switch AUTO FILL IN, 0 to 5 for 32, 16, 12, 8, 4 and 2 bars."
                .into(),
            json!({ "steps": { "type": "array", "minItems": 1, "maxItems": MOST_STEPS, "items": {
                "type": "object",
                "properties": {
                    "press": buttons, "hold": buttons, "release": buttons,
                    "turn": { "type": "string", "enum": ["VALUE", "TEMPO"] }, "by": { "type": "integer", "minimum": -1000, "maximum": 1000 },
                    "set": { "type": "string" }, "to": { "type": "integer", "minimum": 0, "maximum": 255 },
                    "pad": { "type": "integer", "minimum": 1, "maximum": 255 },
                    "ms": { "type": "integer", "minimum": 1, "maximum": LONGEST },
                    "wait": { "type": "integer", "minimum": 0, "maximum": LONGEST },
                    "wait_for": { "type": "string" }, "timeout": { "type": "integer", "minimum": 1, "maximum": LONGEST },
                },
                "additionalProperties": false,
            } } }),
            &["steps"],
            false,
            true,
        ),
        tool(
            "change_settings",
            "Change the emulator's settings",
            "Changes the settings that are given and returns them all. The four that say start or stand-ins count from the next start of the app or of the device.".into(),
            json!({
                "paused": { "type": "boolean", "description": "Stops the device's clock" },
                "sound": { "type": "boolean", "description": "Whether it is heard now" },
                "sound_to_usb": { "type": "boolean", "description": "Sound goes to the USB audio device for music programs, not to this Mac's output" },
                "also_on_this_mac": { "type": "boolean", "description": "Plays here too while sound goes to USB" },
                "usb": { "type": "boolean", "description": "Whether the USB cable is in, which gives other Mac programs its MIDI ports" },
                "start_with_sound": { "type": "boolean" },
                "start_with_usb": { "type": "boolean" },
                "stand_ins": { "type": "boolean", "description": "Plays made-up sounds for recordings that the sample dump lacks" },
                "show_keys": { "type": "boolean", "description": "Yellow labels with each control's key" },
                "show_moves": { "type": "boolean", "description": "Lights up each button, knob and fader as it is worked, so that the user can follow you" },
                "appearance": { "type": "string", "enum": ["system", "light", "dark"] },
            }),
            &[],
            false,
            false,
        ),
        tool(
            "device",
            "Restart, SD card, EXT IN",
            "`restart` switches it off and on, which loses edits that weren't stored with WRITE; a button kept down with `hold` stays down through it, and CLEAR that way asks for a factory reset. \
             `restart_with_original_memory` does it from the dump, and sets aside everything stored since in a file. `insert_blank_card` puts in a 2 GB SD card, to be formatted under UTILITY. \
             `eject_card` refuses if the card has changes that no file has, unless `discard` is true. `unplug_ext_in` ends what plays into EXT IN."
                .into(),
            json!({
                "action": { "type": "string", "enum": ["restart", "restart_with_original_memory", "insert_blank_card", "eject_card", "unplug_ext_in"] },
                "discard": { "type": "boolean" },
            }),
            &["action"],
            false,
            true,
        ),
        tool(
            "open_files",
            "Open files",
            "Opens files by their full paths, and finds out what each is: firmware, a boot flash dump (kits and patterns), a sample flash dump, memory the emulator saved (.tr8smem), a WAV file to loop into EXT IN, or an SD card image (.img). \
             The files themselves are never changed. All but the last two restart the device, which loses edits that weren't stored with WRITE. `as` is for one file that can't be told."
                .into(),
            json!({ "paths": { "type": "array", "items": { "type": "string" }, "minItems": 1 }, "as": { "type": "string", "enum": ["samples", "card"] } }),
            &["paths"],
            false,
            true,
        ),
        tool(
            "save_file",
            "Save to a new file",
            "Saves to a full path where nothing is yet: `recording`, the last one, as WAV; `card`, the SD card's image; `memory`, all 16 MB of the boot flash with the kits and patterns stored so far; or `report`, a text about the last runs for finding a fault.".into(),
            json!({ "what": { "type": "string", "enum": ["recording", "card", "memory", "report"] }, "path": { "type": "string" } }),
            &["what", "path"],
            false,
            false,
        ),
        tool("start_recording", "Start recording sound", "Records what is heard, until `stop_recording`. Turns sound on, which plays through the user's Mac, and ends a pause. It replaces the last recording.".into(), json!({}), &[], false, false),
        tool(
            "stop_recording",
            "Stop recording sound",
            "Ends the recording and measures it, in dB below full scale: the peak, the average (RMS), and the peak in each of up to 64 equal slices, which shows where the hits are. `save_file` keeps it as WAV. The levels are the DSPs' own, much lower than what the Mac plays.".into(),
            json!({}),
            &[],
            false,
            false,
        ),
        tool(
            "send_midi",
            "Send MIDI to the device",
            "Sends bytes, in hex, to the MIDI IN socket: 992464 plays the bass drum, note 36 on channel 10. The device's own settings under UTILITY decide what it obeys.".into(),
            json!({ "hex": { "type": "string" } }),
            &["hex"],
            false,
            false,
        ),
        tool(
            "inspect",
            "Look inside",
            "`midi`: what the device sent, with times in milliseconds, and its trigger pulses. `core1`: what the firmware prints for its developers. `registers`: hardware it used that has no model, as address, reads, writes and last value. `log`: the end of the app's log, with every control moved and every screen shown.".into(),
            json!({ "what": { "type": "string", "enum": ["midi", "core1", "registers", "log"] }, "last": { "type": "integer", "minimum": 1, "maximum": 1000, "description": "How many lines, 100 if left out. The log stops at 32 KB" } }),
            &["what"],
            true,
            false,
        ),
        tool(
            "read_memory",
            "Read the device's memory",
            format!("Reads up to {MOST_READ} bytes, as hex. `ram` goes by the processors' addresses: {}. `boot_flash` and `sample_flash` go by offset; both hold Roland's data, so don't pass that on.", ram()),
            json!({
                "space": { "type": "string", "enum": ["ram", "boot_flash", "sample_flash"] },
                "address": { "type": "string", "description": "In hex, such as 0x2008fbc4" },
                "length": { "type": "integer", "minimum": 1, "maximum": MOST_READ },
            }),
            &["space", "address", "length"],
            true,
            false,
        ),
        tool(
            "write_memory",
            "Write the device's RAM",
            format!("Writes hex bytes, up to {MOST_READ}, to RAM: {}. For experiments: the firmware can crash, or store what is wrong with the next WRITE. A restart undoes it unless it was stored. The flash chips can't be written this way.", ram()),
            json!({ "address": { "type": "string" }, "hex": { "type": "string" } }),
            &["address", "hex"],
            false,
            true,
        ),
        tool("read_guide", "Read a guide", format!("The emulator's guides: {about_guides}."), json!({ "name": { "type": "string", "enum": guides } }), &["name"], true, false),
    ])
}

fn ram() -> String {
    RAM.map(|(name, base, size)| format!("{name} {base:#010x} to {:#010x}", base + (size - 1))).join(", ")
}

fn schema(tool: &str) -> Option<Value> {
    list().as_array_mut()?.iter_mut().find(|t| t["name"] == tool).map(|t| t["inputSchema"].take())
}

pub fn exists(tool: &str) -> bool {
    schema(tool).is_some()
}

// ---- Arguments -------------------------------------------------------------------------------

/// Checks a value against as much of JSON Schema as `list` uses.
fn check(value: &Value, schema: &Value, name: &str) -> Result<(), String> {
    if let Some(options) = schema["enum"].as_array() {
        let list = || options.iter().map(Value::to_string).collect::<Vec<_>>().join(", ");
        return if options.contains(value) { Ok(()) } else { Err(format!("{name} has to be one of {}", list())) };
    }
    if let Some(options) = schema["anyOf"].as_array() {
        return if options.iter().any(|s| check(value, s, name).is_ok()) { Ok(()) } else { Err(format!("{name} has to be a name or a list of names")) };
    }
    let wrong = |what: &str| Err(format!("{name} has to be {what}"));
    match schema["type"].as_str() {
        Some("boolean") if !value.is_boolean() => wrong("true or false"),
        Some("string") if !value.is_string() => wrong("text"),
        Some("integer") => {
            let (least, most) = (schema["minimum"].as_i64().unwrap_or(i64::MIN), schema["maximum"].as_i64().unwrap_or(i64::MAX));
            match value.as_i64() {
                Some(n) if (least..=most).contains(&n) => Ok(()),
                _ => wrong(&format!("a whole number from {least} to {most}")),
            }
        }
        Some("array") => {
            let Some(items) = value.as_array() else { return wrong("a list") };
            if items.is_empty() {
                return wrong("a list with something in it");
            }
            if schema["maxItems"].as_u64().is_some_and(|most| items.len() as u64 > most) {
                return wrong(&format!("at most {} long", schema["maxItems"]));
            }
            items.iter().enumerate().try_for_each(|(n, item)| check(item, &schema["items"], &format!("{name}[{n}]")))
        }
        Some("object") => {
            let Some(object) = value.as_object() else { return wrong("an object") };
            if let Some(missing) = schema["required"].as_array().into_iter().flatten().filter_map(Value::as_str).find(|k| !object.contains_key(*k)) {
                return Err(format!("{name} needs {missing:?}"));
            }
            object.iter().try_for_each(|(key, item)| match schema["properties"].get(key) {
                Some(schema) => check(item, schema, &format!("{name}.{key}")),
                None => Err(format!("{name} has no {key:?}")),
            })
        }
        _ => Ok(()),
    }
}

fn text(args: &Value, name: &str) -> String {
    args[name].as_str().unwrap_or_default().into()
}

fn hex(digits: &str) -> Result<Vec<u8>, String> {
    let digits: Vec<u8> = digits.bytes().filter(|b| !b.is_ascii_whitespace()).collect();
    if digits.is_empty() || digits.len() % 2 != 0 || !digits.iter().all(u8::is_ascii_hexdigit) {
        return Err("The bytes have to be pairs of hex digits.".into());
    }
    let digit = |b: u8| (b as char).to_digit(16).unwrap() as u8;
    Ok(digits.chunks(2).map(|d| digit(d[0]) << 4 | digit(d[1])).collect())
}

fn address(digits: &str) -> Result<u32, String> {
    let bare = digits.trim_start_matches("0x").trim_start_matches("0X");
    // Without the check a sign would pass.
    let valid = bare.bytes().all(|b| b.is_ascii_hexdigit());
    u32::from_str_radix(bare, 16).ok().filter(|_| valid).ok_or(format!("{digits:?} isn't an address in hex."))
}

fn full_path(path: &str) -> Result<PathBuf, String> {
    let path = PathBuf::from(path);
    if path.is_absolute() { Ok(path) } else { Err(format!("{} isn't a full path.", path.display())) }
}

/// By the names on the panel, and by those in the guides.
fn button(name: &str) -> Result<u8, String> {
    let short = match name.to_uppercase().as_str() {
        "START/STOP" | "STOP" => "START",
        "ACCENT STEP" => "ACCENT",
        "AUTO FILL IN ON" => "AUTO FILL IN",
        "MASTER FX ON" => "MASTER FX",
        _ => name,
    };
    front::button_named(short).ok_or(format!("There is no button {name:?}."))
}

fn buttons(names: &Value) -> Result<Vec<u8>, String> {
    match names {
        Value::Array(names) => names.iter().map(|n| button(n.as_str().unwrap_or_default())).collect(),
        name => Ok(vec![button(name.as_str().unwrap_or_default())?]),
    }
}

fn knobs() -> impl Iterator<Item = (String, u8)> {
    let lanes = front::TRACKS.iter().zip(front::LANES).flat_map(|(track, ids)| LANE.iter().zip(ids).map(move |(part, id)| (format!("{track} {part}"), id)));
    lanes.chain(KNOBS.map(|(name, id)| (name.into(), id)))
}

fn knob(name: &str) -> Result<u8, String> {
    let want = name.to_uppercase();
    knobs().find(|k| k.0 == want).map(|k| k.1).ok_or(format!("There is no knob {name:?}."))
}

#[derive(Debug, PartialEq)]
enum Step {
    Press(Vec<u8>, u64),
    Hold(Vec<u8>),
    /// Everything it holds, if none are named.
    Release(Option<Vec<u8>>),
    Turn(usize, i32),
    Set(u8, u8),
    Pad(u8, u64),
    Wait(u64),
    WaitFor(String, u64),
}

impl Step {
    fn read(step: &Value) -> Result<Step, String> {
        const KINDS: [(&str, &str); 8] = [("press", "ms"), ("hold", ""), ("release", ""), ("turn", "by"), ("set", "to"), ("pad", "ms"), ("wait", ""), ("wait_for", "timeout")];
        let object = step.as_object().ok_or("it isn't an object")?;
        let mut kinds = KINDS.iter().filter(|k| object.contains_key(k.0));
        let (Some(&(kind, extra)), None) = (kinds.next(), kinds.next()) else {
            return Err("it needs exactly one of press, hold, release, turn, set, pad, wait and wait_for".into());
        };
        if let Some(other) = object.keys().find(|k| *k != kind && *k != extra) {
            return Err(format!("{other:?} doesn't go with {kind:?}"));
        }
        let what = &step[kind];
        let number = |usual: Option<i64>| step[extra].as_i64().or(usual).ok_or(format!("{kind:?} needs {extra:?}"));
        Ok(match kind {
            "press" => Step::Press(buttons(what)?, number(Some(TAP as i64))? as u64),
            "hold" => Step::Hold(buttons(what)?),
            "release" if what == "all" => Step::Release(None),
            "release" => Step::Release(Some(buttons(what)?)),
            "turn" => Step::Turn((what == "TEMPO") as usize, number(None)? as i32),
            "set" => {
                let (id, to) = (knob(what.as_str().unwrap_or_default())?, number(None)? as u8);
                if id == front::K_FILL_IN && to > 5 {
                    return Err("AUTO FILL IN goes from 0 to 5".into());
                }
                Step::Set(id, to)
            }
            "pad" => Step::Pad(what.as_u64().unwrap_or_default() as u8, number(Some(TAP as i64))? as u64),
            "wait" => Step::Wait(what.as_u64().unwrap_or_default()),
            _ => Step::WaitFor(text(step, kind), number(Some(5000))? as u64),
        })
    }

    /// The most device time it takes.
    fn takes(&self) -> u64 {
        match self {
            Step::Press(ids, ms) => 2 * ids.len() as u64 * CHORD + ms + AFTER,
            Step::Pad(_, ms) => ms + AFTER,
            Step::Hold(_) | Step::Release(_) | Step::Turn(..) | Step::Set(..) => CHORD,
            Step::Wait(ms) | Step::WaitFor(_, ms) => *ms,
        }
    }
}

// ---- What the panel shows --------------------------------------------------------------------

/// The two lines, with a dot for each picture the firmware drew itself.
fn screen(frame: &Frame) -> [String; 2] {
    if !frame.lcd_on {
        return Default::default();
    }
    frame.lcd.map(|row| row.iter().map(|&c| if (0x20..0x7f).contains(&c) { c as char } else { '·' }).collect::<String>().trim_end().into())
}

/// The firmware lets buttons glow a little when they are off, by up to 15 of the 255. A weak step has 31.
const GLOW: u8 = 20;
/// The pad glows more.
const PAD_GLOW: u8 = 40;

/// `None` for a light that is off or only glows. One of many colours gives its red, green and blue.
fn light(frame: &Frame, led: Led) -> Option<String> {
    let v = |n: u8| Some(frame.leds[n as usize]).filter(|&v| v > GLOW).map_or(0, |v| (u32::from(v) * 2).min(255));
    let (r, g, b) = match led {
        Led::One(n) => return (v(n) > 0).then(|| if v(n) >= 100 { "on".into() } else { "dim".into() }),
        Led::RedGreen(r, g) => (v(r), v(g), 0),
        Led::Rgb(r, g, b) => (v(r), v(g), v(b)),
    };
    (r + g + b > 0).then(|| format!("#{r:02x}{g:02x}{b:02x}"))
}

/// Every button that is down, whoever holds it.
fn down(app: &App) -> Vec<String> {
    app.hands.down().into_iter().filter(|&id| id != PAD).map(front::button_name).collect()
}

fn panel(app: &App, all: bool) -> Result<Value, String> {
    let frame = current(app)?.1;
    let ids = (0..front::BUTTONS.len() as u8).chain([front::SHIFT, front::CLEAR]);
    let mut lights: Map<String, Value> = ids.filter_map(|id| Some((front::button_name(id), light(&frame, front::button_led(id)?)?.into()))).collect();
    if frame.leds[front::PAD_LED as usize] > PAD_GLOW {
        lights.insert("trigger pad".into(), "on".into());
    }
    let mut panel = json!({ "ms": frame.ms, "screen": screen(&frame), "tempo": lcd::digits(&frame), "lights": lights, "down": down(app) });
    if let Some(fault) = &frame.fault {
        panel["fault"] = fault.as_str().into();
    }
    if all {
        let faders = front::TRACKS.iter().enumerate().map(|(n, track)| (track.to_string(), json!(front::fader_leds(n).map(|led| light(&frame, led)))));
        panel["fader_lights_upper_and_lower"] = Value::Object(faders.collect());
        panel["knobs"] = Value::Object(knobs().map(|(name, id)| (name, app.values[id as usize].into())).collect());
    }
    Ok(panel)
}

/// How often the device has been started, and what it shows now.
fn current(app: &App) -> Result<(u64, Frame), String> {
    let run = app.run.as_ref().ok_or("No firmware is running. `open_files` starts it.")?;
    let frame = Frame { paused: app.frame.paused, ..run.engine.frame() };
    Ok((app.starts, frame))
}

fn settings(app: &App) -> Value {
    json!({
        "paused": app.frame.paused,
        "sound": app.sound,
        "sound_to_usb": app.usb_sound,
        "also_on_this_mac": app.also,
        "usb": app.usb,
        "start_with_sound": !app.settings.start_silent,
        "start_with_usb": app.settings.start_usb,
        "stand_ins": app.stand_ins,
        "show_keys": app.labels,
        "show_moves": app.moves.shown,
        "appearance": match app.settings.scheme {
            ColorScheme::Dark => "dark",
            ColorScheme::Light => "light",
            _ => "system",
        },
    })
}

fn status(app: &App) -> Value {
    let mut status = json!({
        "app_version": crate::VERSION,
        "running": app.run.is_some(),
        "message_to_the_user": app.message.as_ref().map(|m| &m.0),
        "settings": settings(app),
        "files": { "firmware": app.files.firmware, "boot_flash_dump": app.files.flash, "sample_flash_dump": app.files.samples },
        "sd_card": app.slot.as_ref().map(|s| json!({ "name": s.name, "about": s.about(), "unsaved_changes": s.unsaved() })),
        "ext_in": app.plug.as_ref().map(Plug::about),
        "last_recording_seconds": app.take.as_ref().map(seconds),
    });
    if let (Some(run), Ok((_, frame))) = (&app.run, current(app)) {
        let details = run.engine.details();
        status["device"] = json!({
            "firmware": if run.media.known { "TR-8S v3.00" } else if run.media.usbdiag { "usbdiag" } else { "unknown" },
            "ms": frame.ms,
            "fault": frame.fault,
            "speed": frame.speed,
            "sound_quality": frame.quality,
            "gaps_in_sound": details.sound.map(|s| s.1),
            "recording_ms": frame.recording,
            "stored_changes": details.keeping,
            "midi_in_port": details.midi_port,
            "usb": details.usb,
            "usb_midi_ports": details.usb_ports,
            "ext_in_peak": details.ext_in,
            "recordings_played_as_stand_ins": details.recordings[1],
            "recordings_missing_and_silent": details.recordings[2],
        });
    }
    status
}

fn seconds(take: &Take) -> f64 {
    take.len() as f64 / tr8s_emu::dsp::SAMPLE_HZ as f64
}

/// Decibels below full scale, to a tenth. Silence is `None`.
fn db(level: f32) -> Option<f64> {
    (level > 1e-6).then(|| (f64::from(level).log10() * 200.0).round() / 10.0)
}

fn measure(take: &Take) -> Value {
    let peak = |part: &[[f32; 2]]| part.iter().flatten().fold(0f32, |m, v| m.max(v.abs()));
    let power: f64 = take.iter().flatten().map(|&v| f64::from(v) * f64::from(v)).sum();
    // Slices of whole milliseconds.
    let slice = take.len().div_ceil(64).next_multiple_of(96).max(96);
    json!({
        "seconds": seconds(take),
        "peak_db": db(peak(take)),
        "rms_db": db((power / (2 * take.len()).max(1) as f64).sqrt() as f32),
        "slice_ms": slice / 96,
        "slice_peaks_db": take.chunks(slice).map(|part| db(peak(part))).collect::<Vec<_>>(),
    })
}

// ---- Doing it --------------------------------------------------------------------------------

/// One agent, for as long as it's connected.
pub struct Session {
    pub(super) door: Door,
    pub(super) id: u32,
}

impl Session {
    pub fn call(&self, tool: &str, args: &Value) -> Result<Value, String> {
        check(args, &schema(tool).ok_or(format!("There is no tool {tool:?}."))?, "arguments")?;
        match tool {
            "status" => self.door.look(|app| status(app)),
            "read_panel" => self.door.look(|app| panel(app, true))?,
            "operate" => self.operate(args),
            "change_settings" => {
                let args = args.clone();
                self.door.act(move |app| change_settings(app, &args))?
            }
            "device" => {
                let (action, discard) = (text(args, "action"), args["discard"] == true);
                self.door.act(move |app| device(app, &action, discard))?
            }
            "open_files" => self.open_files(args),
            "save_file" => self.save_file(args),
            "start_recording" => self.door.act(start_recording)?,
            "stop_recording" => self.stop_recording(),
            "send_midi" => {
                let bytes = hex(&text(args, "hex"))?;
                if bytes.len() > MOST_MIDI {
                    return Err(format!("At most {MOST_MIDI} bytes at once."));
                }
                self.door.act(move |app| {
                    if current(app)?.1.paused {
                        return Err("The emulator is paused, and would miss it.".into());
                    }
                    let sent = bytes.len();
                    app.send(Command::Midi(Instant::now(), bytes));
                    Ok(json!({ "bytes_sent": sent }))
                })?
            }
            "inspect" => self.inspect(&text(args, "what"), args["last"].as_u64().unwrap_or(100) as usize),
            "read_memory" => {
                let (space, at, length) = (text(args, "space"), address(&text(args, "address"))?, args["length"].as_u64().unwrap_or_default() as usize);
                let bytes = self.memory(|reply| Command::Look { space, at, length, reply })?;
                Ok(json!({ "address": format!("{at:#010x}"), "hex": bytes.iter().map(|b| format!("{b:02x}")).collect::<String>() }))
            }
            "write_memory" => {
                let (at, bytes) = (address(&text(args, "address"))?, hex(&text(args, "hex"))?);
                if bytes.len() as u64 > MOST_READ {
                    return Err(format!("At most {MOST_READ} bytes at once."));
                }
                let length = bytes.len();
                self.memory(|reply| Command::Poke { at, bytes, reply })?;
                Ok(json!({ "bytes_written": length }))
            }
            _ => Ok(GUIDES.iter().find(|g| g.0 == args["name"]).map_or(Value::Null, |g| g.2.into())),
        }
    }

    /// Looks until `done` has something to say, for at most this long.
    fn until<T: Send + 'static>(&self, longest: Duration, late: &str, done: impl Fn(&mut App) -> Option<T> + Clone + Send + 'static) -> Result<T, String> {
        let start = Instant::now();
        loop {
            let done = done.clone();
            // What this finds out may be worth drawing.
            if let Some(found) = self.door.act(move |app| done(app))? {
                return Ok(found);
            }
            if start.elapsed() > longest {
                return Err(late.into());
            }
            std::thread::sleep(Duration::from_millis(50));
        }
    }

    // ---- Controls ----

    fn operate(&self, args: &Value) -> Result<Value, String> {
        let steps = args["steps"].as_array().into_iter().flatten().enumerate();
        let steps = steps.map(|(n, step)| Step::read(step).map_err(|e| format!("Step {}: {}. Nothing was done.", n + 1, e.trim_end_matches('.')))).collect::<Result<Vec<_>, _>>()?;
        if steps.iter().map(Step::takes).sum::<u64>() > LONGEST {
            return Err(format!("These steps could take over {} seconds. Nothing was done: use several calls.", LONGEST / 1000));
        }
        let run = self.door.look(|app| Ok::<_, String>(current(app)?.0))??;
        let panel = || self.door.look(|app| panel(app, false))?;
        for (n, step) in steps.iter().enumerate() {
            self.step(step, run).map_err(|e| {
                let now = panel().map_or(String::new(), |p| format!(" The panel now: {p}"));
                format!("Step {}: {e}{now}", n + 1)
            })?;
        }
        if !steps.iter().all(|s| matches!(s, Step::Wait(_) | Step::WaitFor(..))) {
            self.pass(SETTLE, run)?;
        }
        panel()
    }

    fn step(&self, step: &Step, run: u64) -> Result<(), String> {
        match step {
            Step::Press(ids, ms) => {
                self.hold(ids, run)?;
                let held = self.pass(*ms, run);
                // SHIFT goes up last, and later: the firmware sees it sooner than the others, and then gives a weak
                // beat the light of a strong one. All go up even if the user has paused it meanwhile.
                for (n, id) in ids.iter().enumerate().rev() {
                    self.release(&[*id])?;
                    if n > 0 && held.is_ok() {
                        let _ = self.pass(CHORD, run);
                    }
                }
                held?;
                self.pass(AFTER, run)
            }
            Step::Hold(ids) => self.hold(ids, run),
            Step::Release(ids) => {
                match ids {
                    Some(ids) => self.release(ids)?,
                    None => {
                        let by = By::Agent(self.id);
                        self.door.act(move |app| app.drop_by(by))?;
                    }
                }
                self.pass(CHORD, run)
            }
            &Step::Turn(which, by) => {
                self.door.act(move |app| {
                    // The panel can't report more at once.
                    let way = by.signum();
                    (0..by.abs()).step_by(63).for_each(|from| app.turn(which, way * (by.abs() - from).min(63)));
                })?;
                self.pass(CHORD, run)
            }
            &Step::Set(id, to) => {
                self.door.act(move |app| app.set_value(id, to.into()))?;
                self.pass(CHORD, run)
            }
            &Step::Pad(force, ms) => {
                let by = By::Agent(self.id);
                self.door.act(move |app| {
                    if app.held(PAD) || app.pad_down {
                        return Err("the pad is down already.".to_string());
                    }
                    app.hit_pad(by, force);
                    Ok(())
                })??;
                let held = self.pass(ms, run);
                self.release(&[PAD])?;
                held?;
                self.pass(AFTER, run)
            }
            &Step::Wait(ms) => self.pass(ms, run),
            Step::WaitFor(text, timeout) => {
                let from = self.now(run)?.ms;
                loop {
                    let frame = self.now(run)?;
                    if screen(&frame).iter().any(|line| line.contains(text)) {
                        return Ok(());
                    }
                    if frame.ms >= from + timeout {
                        return Err(format!("the screen didn't show {text:?} within {timeout} ms."));
                    }
                    self.pass(20, run)?;
                }
            }
        }
    }

    /// Puts buttons down one after the other, so that the first counts as held when the next comes.
    fn hold(&self, ids: &[u8], run: u64) -> Result<(), String> {
        let by = By::Agent(self.id);
        for (n, &id) in ids.iter().enumerate() {
            let done = self.door.act(move |app| {
                if app.held(id) {
                    return Err(format!("{} is down already.", front::button_name(id)));
                }
                app.hold_by(by, id);
                Ok(())
            })?;
            // After an error none stays down that this has pressed, and only those.
            let pressed = n + usize::from(done.is_ok());
            if let Err(e) = done.and_then(|()| self.pass(CHORD, run)) {
                self.release(&ids[..pressed])?;
                return Err(e);
            }
        }
        Ok(())
    }

    /// Lets go of what this agent holds of these.
    fn release(&self, ids: &[u8]) -> Result<(), String> {
        let (by, ids) = (By::Agent(self.id), ids.to_vec());
        self.door.act(move |app| ids.iter().rev().for_each(|&id| app.release_by(by, id)))
    }

    /// The panel now, if time goes on there.
    fn now(&self, run: u64) -> Result<Frame, String> {
        let (started, frame) = self.door.look(|app| current(app))??;
        match () {
            _ if started != run => Err("the device was started again meanwhile.".into()),
            _ if frame.paused => Err("the emulator is paused. `change_settings` can resume it.".into()),
            _ if frame.fault.is_some() => Err(format!("the firmware has stopped. {}", frame.fault.unwrap())),
            _ => Ok(frame),
        }
    }

    /// Lets that much of the device's time pass.
    fn pass(&self, ms: u64, run: u64) -> Result<(), String> {
        let (start, from) = (Instant::now(), self.now(run)?.ms);
        let mut left = ms;
        while left > 0 {
            std::thread::sleep(Duration::from_millis(left.clamp(2, 100)));
            left = (from + ms).saturating_sub(self.now(run)?.ms);
            if start.elapsed() > Duration::from_millis(4 * ms + 5000) {
                return Err("the emulator runs far too slowly: the Mac is busy.".into());
            }
        }
        Ok(())
    }

    // ---- Files and sound ----

    fn open_files(&self, args: &Value) -> Result<Value, String> {
        let paths = args["paths"].as_array().into_iter().flatten().map(|p| full_path(p.as_str().unwrap_or_default())).collect::<Result<Vec<_>, _>>()?;
        for path in &paths {
            // Reading a pipe or a device would never end, and hold up the window.
            let found = std::fs::metadata(path).map_err(|e| format!("{}: {e}. Nothing was opened.", path.display()))?;
            if !found.is_file() {
                return Err(format!("{} isn't a file. Nothing was opened.", path.display()));
            }
        }
        let kind = text(args, "as");
        if !kind.is_empty() && paths.len() != 1 {
            return Err("`as` goes with one file. Nothing was opened.".into());
        }
        let (opening, changed) = self.door.act(move |app| {
            let before = marks(app);
            app.message = None;
            match kind.as_str() {
                "samples" => app.open_samples(&paths[0]),
                "card" => app.insert_card(&paths[0].to_string_lossy()),
                _ => app.open(&paths),
            }
            (app.opening.is_some(), before != marks(app))
        })?;
        if opening {
            self.until(Duration::from_secs(20), "The sound file is still being read.", |app| {
                app.check_input();
                app.opening.is_none().then_some(())
            })?;
        }
        self.door.look(move |app| {
            let message = app.message.as_ref().map_or("Opened.".into(), |m| m.0.clone());
            let playing = opening && matches!(app.plug, Some(Plug::File { .. })) && !message.starts_with("Couldn't");
            if changed || playing { Ok(json!({ "result": message, "running": app.run.is_some() })) } else { Err(message) }
        })?
    }

    fn save_file(&self, args: &Value) -> Result<Value, String> {
        let path = full_path(&text(args, "path"))?;
        if path.symlink_metadata().is_ok() {
            return Err(format!("{} is there already. Choose another name.", path.display()));
        }
        if !path.parent().is_some_and(Path::is_dir) {
            return Err(format!("There is no folder for {}.", path.display()));
        }
        let (what, to) = (text(args, "what"), path.clone());
        match what.as_str() {
            "recording" => {
                let take = self.door.look(|app| app.take.clone())?.ok_or("There is no recording.")?;
                sound::save(&take, &path).map_err(|e| e.to_string())?;
            }
            "report" => {
                let report = crate::report::make()?;
                std::fs::write(&path, report).map_err(|e| e.to_string())?;
            }
            "card" => {
                self.door.act(move |app| {
                    if app.slot.is_none() {
                        return Err("There is no card in the slot.".to_string());
                    }
                    if app.saving.is_some() {
                        return Err("The card is being saved already.".into());
                    }
                    app.save_card(to);
                    Ok(())
                })??;
                self.until(Duration::from_secs(600), "The card is still being saved.", |app| {
                    app.check_saving();
                    app.saving.is_none().then_some(())
                })?;
            }
            _ => {
                self.door.act(move |app| {
                    current(app)?;
                    app.message = None;
                    app.save_dump(to);
                    Ok::<_, String>(())
                })??;
                let to = path.clone();
                self.until(Duration::from_secs(20), "The memory wasn't saved in time.", move |app| {
                    app.check_news();
                    let failed = app.message.as_ref().is_some_and(|m| m.0.starts_with("Couldn't save"));
                    (failed || to.exists()).then_some(())
                })?;
            }
        }
        match std::fs::metadata(&path) {
            Ok(file) => Ok(json!({ "saved": path, "size": bytes(file.len()) })),
            Err(e) => {
                let why = self.door.look(|app| app.message.as_ref().map(|m| m.0.clone()))?;
                Err(why.unwrap_or(format!("Couldn't save it: {e}")))
            }
        }
    }

    fn stop_recording(&self) -> Result<Value, String> {
        let before = self.door.act(|app| {
            if current(app)?.1.recording.is_none() && app.frame.recording.is_none() {
                return Err("Nothing is being recorded.".to_string());
            }
            // The window may not know yet that it began.
            app.frame.recording = app.frame.recording.or(Some(0));
            let before = app.take.clone();
            app.toggle_recording();
            Ok(before)
        })??;
        let take = self.until(Duration::from_secs(10), "The recording was too short to keep.", move |app| {
            app.check_take();
            let new = |t: &&Take| before.as_ref().is_none_or(|b| !Arc::ptr_eq(b, t));
            app.take.as_ref().filter(new).cloned()
        })?;
        Ok(measure(&take))
    }

    // ---- Inside ----

    fn inspect(&self, what: &str, last: usize) -> Result<Value, String> {
        if what == "log" {
            let path = log::path().ok_or("There is no home folder.")?;
            let log = std::fs::read(&path).map_err(|e| format!("The log can't be read: {e}"))?;
            let log = String::from_utf8_lossy(&log);
            return Ok(json!({ "file": path, "lines": end(&log, last) }));
        }
        let details = self.door.look(|app| {
            current(app)?;
            Ok::<_, String>(app.run.as_ref().unwrap().engine.details())
        })??;
        Ok(match what {
            "midi" => {
                let sent: Vec<_> = details.midi.iter().skip(details.midi.len().saturating_sub(last)).map(|(ms, line)| json!([ms, line])).collect();
                let pulses = tr8s_emu::io::triggers::JACKS.iter().zip(&details.triggers).map(|(jack, t)| (jack.to_string(), t.0.into()));
                json!({ "sent": sent, "notes_sent": details.notes, "clocks_sent": details.midi_clocks, "bytes_received": details.midi_received, "trigger_pulses": Value::Object(pulses.collect()) })
            }
            "core1" => json!({ "lines": details.console }),
            _ => json!({
                "count": details.unmodelled.len(),
                "registers": details.unmodelled.iter().take(last).map(|&(at, reads, writes, value)| json!([format!("{at:#010x}"), reads, writes, format!("{value:#010x}")])).collect::<Vec<_>>(),
            }),
        })
    }

    fn memory(&self, command: impl FnOnce(std::sync::mpsc::Sender<Result<Vec<u8>, String>>) -> Command) -> Result<Vec<u8>, String> {
        let (tx, rx) = channel();
        let command = command(tx);
        self.door.look(move |app| {
            current(app)?;
            app.send(command);
            Ok::<_, String>(())
        })??;
        rx.recv_timeout(Duration::from_secs(10)).map_err(|_| "The device didn't answer.")?
    }
}

/// The last lines, as many as were asked for and as fit.
fn end(log: &str, last: usize) -> Vec<&str> {
    let mut size = 0;
    let fits = |line: &&str| {
        size += line.len();
        size <= MOST_LOG
    };
    let mut lines: Vec<_> = log.lines().rev().take(last).take_while(fits).collect();
    lines.reverse();
    lines
}

/// What changes when a file has been opened: starts of the device, dumps waiting for firmware, and the card.
fn marks(app: &App) -> (u64, [Option<usize>; 3]) {
    let of = |d: &Option<Arc<Vec<u8>>>| d.as_ref().map(|d| Arc::as_ptr(d) as usize);
    (app.starts, [of(&app.flash), of(&app.nor), app.slot.as_ref().map(|s| Arc::as_ptr(&s.card) as *const () as usize)])
}

fn change_settings(app: &mut App, args: &Value) -> Result<Value, String> {
    let want = |name: &str| args[name].as_bool();
    if want("sound_to_usb") == Some(true) && !app.usb_sound && !usb_device::installed() {
        return Err("The USB audio device isn't installed. The user can do that with “make install” in the emulator's usb-device folder. Nothing was changed.".into());
    }
    if want("usb") == Some(false) && want("sound_to_usb") == Some(true) {
        return Err("Sound can't go to USB without the cable. Nothing was changed.".into());
    }
    if want("paused").is_some_and(|on| on != app.frame.paused) {
        current(app).map_err(|e| format!("{e} Nothing was changed."))?;
        app.toggle_pause();
    }
    if want("usb").is_some_and(|on| on != app.usb) {
        app.toggle_usb();
    }
    if let Some(on) = want("sound_to_usb").filter(|on| *on != app.usb_sound) {
        app.send_sound_to_usb(on);
    }
    if want("also_on_this_mac").is_some_and(|on| on != app.also) {
        app.toggle_also();
    }
    if want("sound").is_some_and(|on| on != app.sound) {
        app.toggle_sound();
    }
    if let Some(on) = want("start_with_sound") {
        app.set_start_silent(!on);
    }
    if let Some(on) = want("start_with_usb") {
        app.set_start_usb(on);
    }
    if let Some(on) = want("stand_ins") {
        app.set_stand_ins(on);
    }
    if want("show_keys").is_some_and(|on| on != app.labels) {
        app.toggle_labels();
    }
    if want("show_moves").is_some_and(|on| on != app.moves.shown) {
        app.toggle_moves();
    }
    if let Some(scheme) = args["appearance"].as_str() {
        app.set_scheme(match scheme {
            "dark" => ColorScheme::Dark,
            "light" => ColorScheme::Light,
            _ => ColorScheme::System,
        });
    }
    Ok(settings(app))
}

fn device(app: &mut App, action: &str, discard: bool) -> Result<Value, String> {
    let done = |app: &App, what: &str| Ok(json!({ "result": app.message.as_ref().map_or(what, |m| &m.0) }));
    match action {
        "restart" | "restart_with_original_memory" => {
            current(app)?;
            if action == "restart" {
                app.restart();
            } else {
                if app.folder.is_none() {
                    return Err("Nothing is kept in this run (--no-save), so `restart` starts from the original.".into());
                }
                app.restart_original();
            }
            done(app, "Restarted. The first pattern shows after about three seconds.")
        }
        "insert_blank_card" => {
            if app.slot.is_some() {
                return Err("There is a card in the slot. Eject it first.".into());
            }
            app.insert_card(&format!("blank:{BLANK_CARD}"));
            done(app, "Inserted.")
        }
        "eject_card" => {
            if app.saving.is_some() {
                return Err("The card is being saved.".into());
            }
            match app.slot.as_ref().map(Slot::unsaved) {
                None => return Err("There is no card in the slot.".into()),
                Some(true) if !discard => return Err("The card has changes that no file has. `save_file` keeps them, or `discard` drops them.".into()),
                Some(_) => app.eject_card(),
            }
            Ok(json!({ "result": "Ejected." }))
        }
        _ => {
            if app.plug.is_none() && app.opening.is_none() {
                return Err("Nothing is in EXT IN.".into());
            }
            app.plug(None);
            Ok(json!({ "result": "Unplugged." }))
        }
    }
}

fn start_recording(app: &mut App) -> Result<Value, String> {
    let frame = current(app)?.1;
    if frame.recording.is_some() || app.frame.recording.is_some() {
        return Err("It is recording already.".into());
    }
    let silent = !app.sound;
    app.toggle_recording();
    Ok(json!({ "recording": true, "turned_sound_on": silent }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_tool_is_described_and_every_name_is_a_control() {
        for tool in list().as_array().unwrap() {
            assert!(tool["description"].as_str().unwrap().len() > 20 && exists(tool["name"].as_str().unwrap()));
        }
        let about = list()[2]["description"].as_str().unwrap().to_string();
        for id in (0..front::BUTTONS.len() as u8).chain([front::SHIFT, front::CLEAR]) {
            let name = front::button_name(id);
            assert_eq!(button(&name), Ok(id));
            assert!(id < 0x18 || about.contains(&name), "{name}");
        }
        let mut ids: Vec<_> = knobs().map(|k| k.1).collect();
        ids.sort();
        // All that the panel has.
        assert_eq!(ids, (0..0x36).collect::<Vec<u8>>());
        assert_eq!(knob("bd tune"), Ok(5));
        assert!(KNOBS.iter().all(|k| about.contains(k.0)));
    }

    #[test]
    fn arguments_are_checked_before_anything_is_done() {
        let fails = |tool: &str, args: Value| check(&args, &schema(tool).unwrap(), "arguments").unwrap_err();
        assert_eq!(fails("device", json!({ "action": "explode" })).split(',').next(), Some("arguments.action has to be one of \"restart\""));
        assert_eq!(fails("device", json!({})), "arguments needs \"action\"");
        assert_eq!(fails("change_settings", json!({ "volume": 3 })), "arguments has no \"volume\"");
        assert_eq!(fails("change_settings", json!({ "sound": "off" })), "arguments.sound has to be true or false");
        assert_eq!(fails("operate", json!({ "steps": [{ "pad": 300 }] })), "arguments.steps[0].pad has to be a whole number from 1 to 255");
        assert_eq!(fails("operate", json!({ "steps": [{ "press": [] }] })), "arguments.steps[0].press has to be a name or a list of names");
        assert!(check(&json!({ "steps": [{ "press": ["SHIFT", "KIT"], "ms": 5 }] }), &schema("operate").unwrap(), "").is_ok());
        assert!(address("0x2008FBC4") == Ok(0x2008_fbc4) && address("+5").is_err() && address("").is_err() && address("123456789").is_err());
        assert!(hex("99 24 64") == Ok(vec![0x99, 0x24, 0x64]) && hex("9").is_err() && hex("é0").is_err() && hex("").is_err());
    }

    #[test]
    fn steps_are_read() {
        let read = |v| Step::read(&v);
        assert_eq!(read(json!({ "press": ["shift", "tr_rec"] })), Ok(Step::Press(vec![front::SHIFT, front::TR_REC], TAP)));
        assert_eq!(read(json!({ "release": "all" })), Ok(Step::Release(None)));
        assert_eq!(read(json!({ "turn": "TEMPO", "by": -2 })), Ok(Step::Turn(1, -2)));
        assert_eq!(read(json!({ "set": "RC LEVEL", "to": 9 })), Ok(Step::Set(0x35, 9)));
        assert!(read(json!({ "set": "AUTO FILL IN", "to": 6 })).is_err());
        assert_eq!(read(json!({ "turn": "VALUE" })), Err("\"turn\" needs \"by\"".into()));
        assert_eq!(read(json!({ "press": "KIT", "by": 1 })), Err("\"by\" doesn't go with \"press\"".into()));
        assert!(read(json!({ "press": "KIT", "wait": 1 })).is_err() && read(json!({})).is_err() && read(json!({ "press": "NOPE" })).is_err());
    }

    #[test]
    fn the_end_of_the_log_is_never_too_long() {
        assert_eq!(end("a\nb\nc\n", 2), ["b", "c"]);
        let line = "x".repeat(MOST_LOG / 2);
        assert_eq!(end(&format!("{line}\n{line}\n{line}\n"), 100).len(), 2);
    }

    #[test]
    fn a_recording_is_measured() {
        let take: Take = Arc::new((0..96_000).map(|n| if (48_000..48_960).contains(&n) { [0.5, 0.0] } else { [0.0; 2] }).collect());
        let found = measure(&take);
        assert_eq!((found["seconds"].as_f64(), found["peak_db"].as_f64(), found["slice_ms"].as_u64()), (Some(1.0), Some(-6.0), Some(16)));
        let slices = found["slice_peaks_db"].as_array().unwrap();
        assert_eq!(slices.iter().enumerate().filter(|s| !s.1.is_null()).map(|s| s.0).collect::<Vec<_>>(), [31]);
    }
}
