# emulator

Run the firmware, or pieces of it, off-device. Implementations sit side by side (e.g. `unicorn-py/`, later `qemu/`), plus a frontend for LCD and controls.

**Policy:** the firmware image is BYO (`artifacts/`). Function addresses and stub details are per-version config in gitignored `artifacts/`. Don't commit emulator-written captures that embed firmware-sourced bytes. Disassembly helpers are local-only and their output is never committed.
