//! The whole way, from the protocol to the firmware, but for the window.
use super::bridge::{Bridge, Said, read, speak};
use super::*;
use crate::tests::image;
use std::sync::mpsc::Receiver;

/// An app without a window, whose thread is the test's, and what agents ask of it.
struct Stage {
    app: App,
    jobs: Receiver<Job>,
    dir: PathBuf,
}

impl Stage {
    fn new(name: &str) -> Stage {
        // Short, as a socket's path has to be.
        let dir = PathBuf::from(format!("/tmp/tr8s-agents-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let mut app = App::new();
        app.sound = false;
        let (tx, jobs) = channel();
        let tx = Mutex::new(tx);
        app.open_agents_with(Some(dir.join("agents/socket")), move |job| drop(tx.lock().unwrap().send(job)));
        assert!(app.agents.is_some(), "{:?}", app.message);
        Stage { app, jobs, dir }
    }

    fn bridge(&self) -> Bridge {
        Bridge::new(Some(self.dir.join("agents/socket")), Default::default())
    }

    /// Runs the agent's side on a thread of its own while the app does as it's asked.
    fn play<T: Send>(&mut self, agent: impl FnOnce() -> T + Send) -> T {
        std::thread::scope(|s| {
            let agent = s.spawn(agent);
            while !agent.is_finished() {
                if let Ok(job) = self.jobs.recv_timeout(Duration::from_millis(5)) {
                    job(&mut self.app);
                }
            }
            agent.join().unwrap()
        })
    }
}

impl Drop for Stage {
    fn drop(&mut self) {
        self.app.agents = None;
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}

/// One line and its answer, on this thread.
fn answer(bridge: &mut Bridge, line: &str) -> Option<Value> {
    match read(line, &bridge.calls) {
        Said::Nothing => None,
        Said::Answer(answer) => Some(answer),
        Said::Call(call) => bridge.make(&call),
    }
}

fn call(bridge: &mut Bridge, tool: &str, arguments: Value) -> Result<Value, String> {
    let request = json!({ "jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": { "name": tool, "arguments": arguments } });
    let mut answer = answer(bridge, &request.to_string()).unwrap();
    assert_eq!(answer["id"], 7, "{answer}");
    let text = answer["result"]["content"][0]["text"].take().as_str().expect("text").to_string();
    if answer["result"]["isError"] == true { Err(text) } else { Ok(serde_json::from_str(&text).unwrap_or(Value::String(text))) }
}

#[test]
fn the_protocol_works_without_the_app() {
    let mut bridge = Bridge::new(Some("/nowhere/socket".into()), Default::default());
    let mut ask = |text: &str| answer(&mut bridge, text);
    let hello = ask(r#"{"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}"#).unwrap();
    assert_eq!((&hello["id"], hello["result"]["protocolVersion"].as_str()), (&json!(0), Some("2025-06-18")));
    let newer = ask(r#"{"jsonrpc":"2.0","id":"a","method":"initialize","params":{"protocolVersion":"2030-01-01"}}"#).unwrap();
    assert_eq!((newer["id"].as_str(), newer["result"]["protocolVersion"].as_str()), (Some("a"), Some("2025-11-25")));
    assert!(ask(r#"{"jsonrpc":"2.0","method":"notifications/initialized"}"#).is_none() && ask("").is_none());
    assert_eq!(ask(r#"{"jsonrpc":"2.0","id":1,"method":"tools/list"}"#).unwrap()["result"]["tools"].as_array().unwrap().len(), 14);
    assert_eq!(ask(r#"{"jsonrpc":"2.0","id":1,"method":"server/discover"}"#).unwrap()["error"]["code"], -32601);
    assert_eq!(ask("nonsense").unwrap()["error"]["code"], -32700);
    assert_eq!(ask(r#"{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"nope"}}"#).unwrap()["error"]["code"], -32602);
    assert!(call(&mut bridge, "status", json!({})).unwrap_err().contains("Settings > General > Agents"));
}

#[test]
fn agents_are_kept_out_unless_allowed() {
    let dir = std::env::temp_dir().join(format!("tr8s-app-agents-{}", std::process::id()));
    let start = || {
        let mut app = App::new();
        app.folder = Some(dir.clone());
        app.read_settings();
        app
    };
    let mut app = start();
    assert!(!app.settings.start_agents && app.agents.is_none());
    app.remember(ALLOWED, true);
    assert!(start().settings.start_agents);
    app.set_agents(false);
    assert!(!start().settings.start_agents);
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn only_one_app_listens_and_only_in_a_closed_folder() {
    let stage = Stage::new("one");
    let path = stage.dir.join("agents/socket");
    assert_eq!(std::fs::metadata(path.parent().unwrap()).unwrap().permissions().mode() & 0o777, 0o700);
    assert!(listen(&path).unwrap_err().contains("another copy"));
    // What a crash leaves behind is no hindrance.
    let left = stage.dir.join("agents/left");
    drop(UnixListener::bind(&left).unwrap());
    assert!(listen(&left).is_ok());
    let open = stage.dir.join("open");
    std::fs::create_dir(&open).unwrap();
    std::fs::set_permissions(&open, std::fs::Permissions::from_mode(0o755)).unwrap();
    assert!(listen(&open.join("socket")).unwrap_err().contains("others can open"));
}

#[test]
fn turning_it_off_cuts_an_agent_off_and_lets_go() {
    let mut stage = Stage::new("off");
    let mut bridge = stage.bridge();
    let seen = stage.play(|| {
        assert!(call(&mut bridge, "operate", json!({ "steps": [{ "wait": 1 }] })).unwrap_err().contains("No firmware is running"));
        call(&mut bridge, "status", json!({})).unwrap()
    });
    assert!(seen["running"] == false && seen["message_to_the_user"].as_str().unwrap().contains("An agent"));
    assert_eq!(stage.app.agents.as_ref().unwrap().connected(), 1);
    stage.app.hold_by(By::Agent(99), 3);
    stage.app.set_agents(false);
    assert!(!stage.app.held(3) && !stage.dir.join("agents/socket").exists());
    assert!(stage.play(|| call(&mut bridge, "status", json!({}))).is_err());
}

#[test]
fn settings_change_only_as_asked() {
    let mut stage = Stage::new("settings");
    let mut bridge = stage.bridge();
    stage.play(|| {
        let mut set = |args| call(&mut bridge, "change_settings", args);
        let now = set(json!({ "usb": true, "sound_to_usb": true, "show_keys": true, "show_moves": true, "appearance": "dark" })).unwrap();
        assert!(now["usb"] == true && now["sound_to_usb"] == true && now["sound"] == false && now["show_moves"] == true && now["appearance"] == "dark", "{now}");
        // Already so.
        assert_eq!(set(json!({ "usb": true, "show_keys": true })).unwrap(), now);
        assert!(set(json!({ "usb": false, "sound_to_usb": true })).is_err());
        assert!(set(json!({ "paused": true, "usb": false })).unwrap_err().contains("Nothing was changed"));
        let now = set(json!({ "usb": false })).unwrap();
        assert!(now["usb"] == false && now["sound_to_usb"] == false, "{now}");
        assert!(set(json!({ "agents": true })).is_err());
    });
}

#[test]
fn an_agent_works_the_real_firmware() {
    let Some(image) = image() else { return };
    let mut stage = Stage::new("works");
    let mut bridge = stage.bridge();
    let dir = stage.dir.clone();
    // As with another program in front.
    stage.app.focused.set(false);
    stage.play(|| {
        let mut call = |tool: &str, args: Value| call(&mut bridge, tool, args);
        assert!(call("open_files", json!({ "paths": ["firmware.bin"] })).unwrap_err().contains("full path"));
        assert!(call("open_files", json!({ "paths": ["/dev/zero"] })).unwrap_err().contains("isn't a file"));
        let opened = call("open_files", json!({ "paths": [image] })).unwrap();
        assert!(opened["running"] == true, "{opened}");
        let panel = call("operate", json!({ "steps": [{ "wait_for": "PTN_001", "timeout": 15000 }] })).unwrap();
        assert_eq!(panel["tempo"], "120.0", "{panel}");

        // A menu, and a value in it.
        let panel = call("operate", json!({ "steps": [{ "press": "UTILITY" }, { "wait_for": "LCD Contrast" }] })).unwrap();
        assert_eq!(panel["lights"]["UTILITY"], "on", "{panel}");
        let panel = call("operate", json!({ "steps": [{ "press": "ENTER" }, { "turn": "VALUE", "by": 2 }] })).unwrap();
        assert!(panel["screen"][1].as_str().unwrap().ends_with('7'), "{panel}");

        // Two buttons together are taken for that.
        let panel = call("operate", json!({ "steps": [{ "press": ["SHIFT", "KIT"] }] })).unwrap();
        assert!(panel["screen"][0].as_str().unwrap().contains("KIT:"), "{panel}");
        assert_eq!(panel["down"], json!([]));

        // What is held stays so between calls and through a restart, though the window isn't in front.
        let panel = call("operate", json!({ "steps": [{ "hold": "SHIFT" }] })).unwrap();
        assert_eq!(panel["down"], json!(["SHIFT"]));
        assert!(call("operate", json!({ "steps": [{ "press": "SHIFT" }] })).unwrap_err().starts_with("Step 1: SHIFT is down already."));
        call("device", json!({ "action": "restart" })).unwrap();
        assert_eq!(call("read_panel", json!({})).unwrap()["down"], json!(["SHIFT"]));
        call("operate", json!({ "steps": [{ "release": "all" }, { "wait_for": "PTN_001", "timeout": 15000 }, { "set": "BD LEVEL", "to": 255 }] })).unwrap();
        let panel = call("read_panel", json!({})).unwrap();
        assert!(panel["knobs"]["BD LEVEL"] == 255 && panel["knobs"]["SD LEVEL"] == 128 && panel["down"] == json!([]), "{panel}");

        // A step on the bass drum, and what comes out of MIDI for it.
        let steps = json!([{ "press": "TR-REC" }, { "press": "BD" }, { "press": "1" }, { "press": "START" }, { "wait": 2500 }]);
        let panel = call("operate", json!({ "steps": steps })).unwrap();
        assert!(panel["lights"].get("START").is_some() && panel["lights"].get("1").is_some(), "{panel}");
        let midi = call("inspect", json!({ "what": "midi" })).unwrap();
        assert!(midi["notes_sent"].as_u64() > Some(0) && midi["sent"].to_string().contains("Note 36 on"), "{midi}");
        call("send_midi", json!({ "hex": "992664" })).unwrap();
        // A weak beat is darker, but not taken for a light that's off.
        let panel = call("operate", json!({ "steps": [{ "press": ["SHIFT", "3"] }, { "press": "START" }] })).unwrap();
        let red = |step: &str| u8::from_str_radix(&panel["lights"][step].as_str().unwrap_or("#00")[1..3], 16).unwrap();
        assert!(red("1") > red("3") && red("3") > 0 && panel["lights"].get("2").is_none() && panel["lights"].get("KIT").is_none(), "{panel}");

        // RAM can be written, and nothing else.
        let at = json!("0x61fffff0");
        call("write_memory", json!({ "address": at, "hex": "c0ffee" })).unwrap();
        assert_eq!(call("read_memory", json!({ "space": "ram", "address": at, "length": 3 })).unwrap()["hex"], "c0ffee");
        for (space, address) in [("ram", "0x61ffffff"), ("ram", "0x40000000"), ("ram", "0xffffffff"), ("boot_flash", "0xffffff"), ("sample_flash", "0xffffffff")] {
            assert!(call("read_memory", json!({ "space": space, "address": address, "length": 2 })).is_err(), "{space} {address}");
        }
        assert!(call("write_memory", json!({ "address": "0x40000000", "hex": "00" })).is_err());
        assert_eq!(call("read_memory", json!({ "space": "boot_flash", "address": "0", "length": 4096 })).unwrap()["hex"].as_str().unwrap().len(), 8192);

        // Files go only where there are none.
        let file = dir.join("memory.bin");
        let saved = call("save_file", json!({ "what": "memory", "path": file })).unwrap();
        assert_eq!(saved["size"], "16 MB");
        assert!(call("save_file", json!({ "what": "memory", "path": file })).unwrap_err().contains("already"));
        assert!(call("save_file", json!({ "what": "recording", "path": dir.join("a.wav") })).unwrap_err().contains("no recording"));
        assert!(call("save_file", json!({ "what": "card", "path": dir.join("a.img") })).unwrap_err().contains("no card"));

        // The card, whose format is a change that only ejecting on purpose loses.
        call("device", json!({ "action": "insert_blank_card" })).unwrap();
        assert!(call("device", json!({ "action": "insert_blank_card" })).is_err());
        assert_eq!(call("status", json!({})).unwrap()["sd_card"]["unsaved_changes"], false);
        call("device", json!({ "action": "eject_card" })).unwrap();
        assert!(call("device", json!({ "action": "eject_card" })).is_err());

        let sound = dir.join("tone.wav");
        std::fs::write(&sound, tr8s_emu::wav::stereo((0..960).map(|_| [0.1; 2]))).unwrap();
        assert!(call("open_files", json!({ "paths": [sound] })).unwrap()["result"].as_str().unwrap().contains("tone.wav"));
        assert_eq!(call("status", json!({})).unwrap()["ext_in"], "tone.wav");
        std::fs::write(&sound, "no sound").unwrap();
        assert!(call("open_files", json!({ "paths": [sound] })).unwrap_err().contains("Couldn't play"));
        call("device", json!({ "action": "unplug_ext_in" })).unwrap();

        // Time stands still, so nothing can be waited for.
        call("change_settings", json!({ "paused": true })).unwrap();
        assert!(call("operate", json!({ "steps": [{ "press": "KIT" }] })).unwrap_err().contains("paused"));
        assert_eq!(call("read_panel", json!({})).unwrap()["down"], json!([]));
        call("change_settings", json!({ "paused": false })).unwrap();
        call("operate", json!({ "steps": [{ "hold": "MUTE" }] })).unwrap();
    });
    assert!(stage.app.held(front_mute()));
    // An agent that goes away lets go.
    drop(bridge);
    let start = std::time::Instant::now();
    while stage.app.held(front_mute()) {
        assert!(start.elapsed() < Duration::from_secs(5), "still held");
        stage.play(|| std::thread::sleep(Duration::from_millis(20)));
    }
}

/// A program that speaks the protocol over pipes, as the real ones do.
#[test]
fn a_long_call_can_be_cancelled_and_holds_nothing_up() {
    let Some(image) = image() else { return };
    let mut stage = Stage::new("cancel");
    let path = stage.dir.join("agents/socket");
    let (input, mut to) = std::io::pipe().unwrap();
    let (from, out) = std::io::pipe().unwrap();
    let bridge = std::thread::spawn(move || speak(BufReader::new(input), out, Some(path)));
    let mut from = BufReader::new(from).lines();
    stage.play(|| {
        let mut send = |value: Value| writeln!(to, "{value}").unwrap();
        let mut hear = || serde_json::from_str::<Value>(&from.next().unwrap().unwrap()).unwrap();
        let tool = |id: u32, name: &str, args: Value| json!({ "jsonrpc": "2.0", "id": id, "method": "tools/call", "params": { "name": name, "arguments": args } });
        let cancel = |id: u32| json!({ "jsonrpc": "2.0", "method": "notifications/cancelled", "params": { "requestId": id } });
        send(tool(1, "open_files", json!({ "paths": [image] })));
        assert_eq!(hear()["id"], 1);
        let start = std::time::Instant::now();
        send(tool(2, "operate", json!({ "steps": [{ "hold": "MUTE" }, { "pad": 200, "ms": 9000 }] })));
        send(tool(3, "operate", json!({ "steps": [{ "wait": 9000 }] })));
        send(tool(4, "status", json!({})));
        send(json!({ "jsonrpc": "2.0", "id": 5, "method": "ping" }));
        // Before the calls that came first.
        assert_eq!(hear()["id"], 5);
        std::thread::sleep(Duration::from_millis(500));
        send(cancel(3));
        send(cancel(2));
        // Neither gets an answer, and the next call goes on.
        let next = hear();
        assert!(next["id"] == 4 && next["result"]["isError"] == false, "{next}");
        assert!(start.elapsed() < Duration::from_secs(6), "{:?}", start.elapsed());
        std::thread::sleep(Duration::from_millis(200));
    });
    assert!(!stage.app.held(front_mute()) && !stage.app.held(crate::hands::PAD) && !stage.app.pad_down);

    // Turning agents away lets go of the pad too.
    writeln!(to, "{}", json!({ "jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": { "name": "operate", "arguments": { "steps": [{ "pad": 200, "ms": 9000 }] } } })).unwrap();
    let start = std::time::Instant::now();
    while !stage.app.pad_down {
        assert!(start.elapsed() < Duration::from_secs(5), "never hit");
        stage.play(|| std::thread::sleep(Duration::from_millis(20)));
    }
    stage.app.set_agents(false);
    assert!(!stage.app.pad_down && !stage.app.held(crate::hands::PAD));
    assert_eq!(serde_json::from_str::<Value>(&from.next().unwrap().unwrap()).unwrap()["result"]["isError"], true);
    drop(to);
    bridge.join().unwrap().unwrap();
}

fn front_mute() -> u8 {
    tr8s_emu::front::MUTE
}
