# libre-tr8s

<p align="center">
  <img src="docs/assets/img/libre-tr8s-header.jpg" width="840"
       alt="Roland TR-8S front panel; its LCD shows the libre-tr8s monitor firmware splash reading 'libre-tr8s   mon 0.1 r3.00' — our own code running on a real unit.">
</p>

**Docs: <https://marekstodolny.github.io/libre-tr8s/>**

**Reverse-engineering, documentation, fixes, mods, patches, and custom firmware for the Roland TR-8S — a community Right-to-Repair project.**

An independent, open toolkit and documentation set built by owners of the Roland TR-8S
drum machine. Its goal is to keep the instrument fully working — fix known bugs, improve
day-to-day ergonomics, and add owner-defined features — now that the manufacturer's active
software support has wound down.

This project works in the spirit of the **Right to Repair**, and within EU law on reverse
engineering for maintenance and interoperability. We believe the owner of a piece of
hardware should be able to repair it and adapt it to their own needs when the manufacturer
no longer ships updates.

## Status at a glance

| Where we are | Status |
|---|---|
| **The synth engine, understood** — the drum-synth DSP instruction set decoded on real silicon, plus an offline [voice toolkit](docs/dsp/index.md): author, emulate and hardware-seal voices | 🟢 Done |
| **Our own code on the unit** — a [100%-custom, keyless standalone firmware](docs/guides/bare-metal-firmware.md) (no Roland code at all) and a patch system that grafts changes into *your* image | 🟢 Done |
| **Fixes & mods on the real firmware** — owner bug-fixes and features, through an easy, repeatable modding platform | 🟡 In progress |
| **A full alternative to Roland's firmware** — a complete custom runtime you could daily-drive | 🔴 Not yet |

→ [Where we're headed](#project-status) is just below; the full checklist lives in
**[ROADMAP.md](ROADMAP.md)**, and the [docs](https://marekstodolny.github.io/libre-tr8s/) go deep.

---

## Ethics and legal (please read)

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

## Why this exists

The TR-8S is a capable instrument that owners intend to keep using for many years. When the
vendor stops fixing bugs, the choices are to live with the defects or to repair the device
ourselves. This project is the second choice, done carefully and in the open, so that what one
owner learns another owner can reuse — instead of everyone re-deriving the same facts alone.

## What this is / isn't

**It is:**
- documentation of the TR-8S's own data files (patterns, kits, tones, samples) and its
  firmware layout, derived by our own static analysis of firmware *you* supply;
- host-side tools: a function-level emulator for testing changes offline, format
  readers/writers, and a SysEx utility;
- a disciplined, evidence-cited knowledge base so findings accumulate instead of evaporating.

**It isn't:**
- a firmware download, a crack, or a redistribution of anything Roland owns;
- a way to pirate sound content;
- a product with any warranty or guarantee of fitness.

## Scope and ceiling (set expectations honestly)

The TR-8S splits work between an ARM application processor (the firmware image we analyse) and
a separate **BMC DSP** co-processor that does the actual per-sample sound synthesis. The DSP's
voice microcode **does** ship inside the update image (it boot-stages to SDRAM), but editing the
image does not let you rewrite the synthesis engine directly — the DSP is a *programmable*
processor reached only at runtime. Recovering what it does is therefore a deeper, hardware-measured
project, and that work is now substantially done: its [instruction set](docs/analysis/internals/dsp-instruction-set.md)
has been decoded by measuring the chip on real hardware.

> There is also a third, smaller **panel sub-CPU** (STM32-class) that handles front-panel I/O;
> its firmware rides inside the same update file and is flashed over an internal UART (see
> [the sub-CPU page](docs/analysis/internals/sub-cpu.md)). It does
> not change the modification ceiling described below — the boundary that matters is the ARM↔DSP one.

That means owner modifications can reach **everything the ARM controls** — the sequencer, the
UI/pages, MIDI and SysEx, file I/O, parameter handling, and *how* and *with what parameters*
voices are triggered. The synthesis engine itself is the separate, deeper target described above:
its [voice toolkit](docs/dsp/index.md) is a full offline pipeline (IR, scheduler, assembler,
bit-exact emulator) with hardware-sealed, runtime-indexed wavetable voices. Large playground on
the ARM side; a genuine hardware project on the DSP side — not a closed door.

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

## Project status

**Current goal:** turn the foothold into the first real fix or feature. Running our own code is done
at every level now — a visual change in the stock image, a patch system that applies our changes to
a user's image, and a 100%-custom image that boots with no Roland code and no decryption key. From
here, fixes and features are ordinary emulator-gated edit cycles; the live monitor settles the
remaining hardware questions.

The path from here:

- **Now** — ship the first bug-fix patch: **importing folders of samples**, for firmware **3.00**.
- **Next** — owner mods, and an easy-to-use modding / patching platform.
- **Then** — a full 100%-custom firmware: a complete alternative to Roland's.

→ Full per-area checklist (done, near-term, longer-term) in **[ROADMAP.md](ROADMAP.md)**.

## Safety model

Two rules keep this from bricking units:

1. **Emulate before flash.** Every change is run against the final patched image bytes in the
   emulator and must behave correctly there *before* it ever touches hardware.
2. **One-command revert.** Keep the original update file staged; reverting to stock is a single,
   rehearsed step, not an improvisation.

A failure must produce an observable signal (a timestamp, an LED, a byte out) before it is
allowed to become a hypothesis. Guessing at a frozen unit wastes the most time of anything.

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
