# Let agents use the emulator

In the app, Help > Letting Agents Use the Emulator opens this page.

Programs such as Claude Code and Codex can work the app: press its buttons, read its screen and lights, record what it
plays, and change its settings. They use the [Model Context Protocol](https://modelcontextprotocol.io) (MCP). **This is off until
you turn it on.**

## Set it up

1. In the app, open TR-8S Emulator > Settings… (⌘,) and turn on **Let agents use the emulator** under General. The
   app remembers it. To allow it once only, start the app with `--agents` instead.
2. The same page then has buttons that copy a command for Claude Code or Codex. Run it once in a terminal. It looks like this:

   ```sh
   claude mcp add --scope user tr8s-emulator -- "$HOME/Applications/TR-8S Emulator.app/Contents/MacOS/tr8s-app" --mcp
   ```

3. Start a new session there, and ask for something: “Put a four-on-the-floor kick in the TR-8S and play it.”

Any other MCP program works too: have it start `tr8s-app --mcp` over stdio. The app has to be running for an agent to do anything
but needn't be when the agent starts.

## What agents can do

| Tool | What it does |
| --- | --- |
| `status` | What is running, how it keeps up, whether changes are saved, what is plugged in, all settings |
| `read_panel` | Screen, tempo, lights, knobs and faders, and the buttons that are down |
| `operate` | Presses, holds and lets go of buttons, turns knobs, hits the pad, waits for a time or a text on the screen |
| `change_settings` | Pause, sound, USB, stand-ins, key labels, lighting up what moves, appearance, and what the app starts with |
| `device` | Restart, go back to the original memory, SD card in and out, unplug EXT IN |
| `open_files`, `save_file` | What the File menu does, by path |
| `start_recording`, `stop_recording` | Records the sound and measures it, as an agent can't hear it |
| `send_midi` | Bytes to MIDI IN |
| `inspect` | MIDI sent, core 1's messages, registers without a model, the log |
| `read_memory`, `write_memory` | RAM; the two flash chips can only be read |
| `read_guide` | These guides, with every button combination |

There is no tool that reads a pattern as a list of steps: an agent sees it as you do, by the lights.

## What to know before you turn it on

- **It is meant to be as able as you are.** An agent can store over your kits and patterns with WRITE, restart the
  device, and play sound through your Mac. What it saves is a new file each time: it can't replace one.
- **It can read the firmware and dumps** through `read_memory`, and what an agent reads goes to whoever runs its model.
- **It can't turn on the microphone** or let itself in: only you can do either.
- **Only programs under your own account can connect,** through a socket in
  `~/Library/Application Support/TR-8S Emulator/agents`. Nothing listens on the network.
- The app says when an agent connects. Turning the switch off cuts it off at once, and lets go of anything it held.
  So does stopping the agent in the middle of something, but what it already did stays done.
- What an agent does with controls is in the log like your own moves, and `tr8s boot --replay` repeats it.

## When it doesn't work

| What you see | Why |
| --- | --- |
| “The emulator can't be reached” | The app isn't running, or the switch is off |
| “another copy of the emulator has them” | Two copies run, and the first one has the agents. Quit it, or start both the second app and its `--mcp` with `TR8S_AGENTS` set to another socket, in a folder that only you can open |
| “the emulator is paused” | Time stands still, so presses do nothing. Resume it, or have the agent do it |
