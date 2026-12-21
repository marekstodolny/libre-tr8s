# libre-tr8s

<p align="center">
  <img src="docs/assets/img/libre-tr8s-header.jpg" width="840"
       alt="Roland TR-8S front panel; its LCD shows the libre-tr8s monitor firmware splash reading 'libre-tr8s   mon 0.1 r3.00' — our own code running on a real unit.">
</p>

**Docs: <https://marekstodolny.github.io/libre-tr8s/>**

**Reverse-engineering, documentation, fixes, mods, patches, and custom firmware for the Roland TR-8S — a community Right-to-Repair project.**

An independent, open toolkit built by owners of the Roland TR-8S drum machine. The goal: keep
the instrument fully working — fix known bugs, improve day-to-day ergonomics, add owner-defined
features — now that the manufacturer's active software support has wound down. The work stays
within EU law on reverse engineering for maintenance and interoperability.

## Status at a glance

| Where we are | Status |
|---|---|
| **The synth engine, understood** — the drum-synth DSP instruction set decoded on real silicon, plus an offline [voice toolkit](docs/dsp/index.md): author, emulate and hardware-seal voices | 🟢 Done |
| **Our own code on the unit** — a [100%-custom, keyless standalone firmware](docs/guides/bare-metal-firmware.md) (no Roland code at all) and a patch system that grafts changes into *your* image | 🟢 Done |
| **Fixes & mods on the real firmware** — first up: a patch to fix **folder sample import** on firmware 3.00; then owner features and an easy, repeatable modding platform | 🟡 In progress |
| **A full alternative to Roland's firmware** — a complete custom runtime you could daily-drive | 🔴 Not yet |

→ Full checklist in **[ROADMAP.md](ROADMAP.md)**, and the [docs](https://marekstodolny.github.io/libre-tr8s/) go deep.

---

## Ethics and legal (please read)

This is maintenance work owners do in the open — what one owner learns, another reuses instead of
re-deriving it alone — and strictly clean-room: we document the device's own data files and firmware
layout from firmware *you* supply, and ship only our own tools. The rules that keep it clean:

- **No manufacturer intellectual property.** This repository contains **no** firmware files,
  no sound samples, and no source code belonging to Roland Corporation. It holds only our own
  analysis notes, documentation, and independently written tools.
- **Bring Your Own Firmware (BYOF).** The tools here operate only on update files that **you**
  downloaded yourself, directly from the manufacturer's official site, for the unit you own.
  Nothing in this repo distributes or reproduces those files — they stay on your machine.
- **No affiliation.** This is an educational and maintenance project. It is **not** affiliated
  with, supported by, or authorized by Roland. All trade names (Roland, TR-8S, ACB, …) belong
  to their respective owners and are used only for identification.
- **Warranty and risk.** Loading modified software onto hardware carries a real risk of
  damaging the device (bricking). **You use these tools entirely at your own risk.** The unit
  is recoverable to stock through the manufacturer's normal firmware-update path; keep a clean
  copy of your original update file before you change anything.

## Scope and ceiling

The firmware we rebuild and flash drives two things. Directly, the **ARM application** — the
sequencer, the UI, MIDI/SysEx, file I/O, and how and when each voice is triggered — all reachable by
a patch today. Behind it, a separate **BMC DSP** does the actual per-sample sound synthesis.

The DSP is the deeper target, but it isn't off-limits: Roland ships new synthesis models in ordinary
firmware updates (the CR-78 instruments in v3.00, the FM generator in v2.00), so new DSP sounds do
arrive through the same update channel we work in. We've
[decoded the DSP's instruction set](docs/analysis/internals/dsp-instruction-set.md) on real hardware
and can author and emulate voices offline with the [voice toolkit](docs/dsp/index.md). What's left is
to deliver synthesis *we* wrote onto the device and hear it — the open frontier, and the 🔴 goal above.

## Repository layout

```
libre-tr8s/
  README.md · ROADMAP.md · QUICKSTART.md   start here
  PUBLISHING-POLICY.md                      what may / must not be published here
  docs/                                     documentation (and the published site)
  src/                                      our tooling:
    formats/                                  readers/writers, incl. the Rust tr8s-core crate
    emulator/                                 the function-level emulator (offline testing)
    analysis/                                 graduated analysis tools
    device/ · patching/                       firmware-side and patch code
  tools/                                    supporting scripts (docs preview, …)
  agents/                                   the analysis-pipeline harness
  artifacts/                                BYO firmware + built products — git-ignored (only MANIFEST tracked)
  local/                                    machine-only, git-ignored — never committed (see below)
  Makefile                                  build / preview targets (make docs, make products, …)
  .claude/skills/publishing-guard           pre-commit guard enforcing the policy
```

Firmware and binary artifacts are **git-ignored on purpose** (see `.gitignore`) so that a
manufacturer file can never be committed by accident. Keep your own firmware outside the repo,
or in an ignored path.

The **`local/`** tree is the machine-only side of the project: it stays off GitHub by design and
holds your own firmware key material, the grey-area decrypt/build research that sits outside this
repo's clean-room line, bulky intermediate outputs, and the analysis-pipeline runtime. What is
*learned* there is written up clean-room in `docs/`; what is *done* there — anything touching the
manufacturer's key or ciphertext — never enters the repo. Its layout is documented in a
`local/README.md` that is itself git-ignored.

## Safety model

**The tools here read by default.** usbdiag and the other diagnostics dump and inspect; they do
**not** write boot ROM, NOR, or any flash unless a build is explicitly compiled with a write/flash
feature turned on. Assume a tool is read-only unless its own build says otherwise.

Two rules keep flashing from bricking units:

1. **Emulate before flash.** Every change is run against the final patched image bytes in the
   emulator and must behave correctly there *before* it ever touches hardware.
2. **One-command revert.** Keep the original update file staged; reverting to stock is a single,
   rehearsed step, not an improvisation.

A failure must produce an observable signal (a timestamp, an LED, a byte out) before it is
allowed to become a hypothesis. Guessing at a frozen unit wastes the most time of anything.

**The deeper into the hardware you go, the easier it is to brick.** Flashing an ordinary firmware
image is the mild end. The real danger is what a tool does once it *has* write access: a bug, a wrong
address, or invalid use can corrupt flash or the device's boot/recovery firmware — and a damaged boot
ROM is the one failure the normal update path cannot undo. If you are reverse-engineering, go slowly:
**dump everything you can first** and keep verified copies off the device, turn on write/flash
features only when you deliberately intend to, and treat the boot ROM as off-limits — never let a tool
overwrite it.

## Contributing

New here? Follow [`QUICKSTART.md`](QUICKSTART.md): get the files, verify them, build the products,
then pick something to work on.

Findings belong in the knowledge base with the evidence that supports them, tagged as
*observed*, *inferred*, or *unknown* — not as unsourced claims. Open questions are tracked, not
quietly dropped. Bring your own firmware; never commit one.

## License

Licensed per area; see [`LICENSE`](LICENSE) and the full texts in [`LICENSES/`](LICENSES/).

- Documentation: [CC BY-SA 4.0](LICENSES/CC-BY-SA-4.0.txt)
- Tools, emulator, formats, analysis: [GPL-3.0-or-later](LICENSES/GPL-3.0-or-later.txt)
- Firmware-side and patching code (`src/device/`, `src/patching/`): [MPL-2.0](LICENSES/MPL-2.0.txt)

Copyright (c) 2026 @marekstodolny and contributors, maintainers of libre-tr8s; keep [`NOTICE`](NOTICE) with copies. These licences cover only
this repository's own work and grant nothing in Roland's firmware, samples, software or
trademarks. Contributions: see [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

*Not affiliated with Roland Corporation. Roland and TR-8S are trademarks of their respective
owners. Use at your own risk.*
