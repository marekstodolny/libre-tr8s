# Changes

The app and `tr8s` share one version. TR-8S Emulator > About shows it, and so do `tr8s-app --version` and `tr8s --version`.

## Unreleased

- Runs [The Construct OS](https://lihuelsosa.com/construct/) 1.6.2, straight from its update file, with sound, lights and the tempo display.
- On Apple silicon, firmware that keeps the processor cores busy runs about five times as fast, enough to play The Construct OS live.
- View > Show Moves (⇧⌘K) lights up each button, knob and fader as you or an agent works it.
- The cursor on the display no longer jumps about while a pattern plays.
- When the Mac's sound output takes a while to start, as a Bluetooth headset can, the TR-8S carries on without sound until it does. It used to stand still.
- Opening or closing the inspector moves the whole panel at once. The printed lines and lettering used to get there first.
- `tr8s boot --replay` no longer fails on a run that took sound from the Mac over USB.

## 0.2.0

- Agents can use the app over MCP, once you allow it in Settings. They can cancel a call, and let go of everything when they leave.
- Settings has tabs, and holds the files and all preferences.
- Messages are in the title bar.
- Help opens more of the guides, and About says what this is and which build. Licences and Notices are there too.
- The filter in 2-15's snare works, and a new kit no longer makes the sound fall behind.

## 0.1.0

Everything before versions were kept, up to the first Settings window.
