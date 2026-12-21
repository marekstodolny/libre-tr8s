---
title: libre-tr8s
nav_order: 1
---

# libre-tr8s

Reverse-engineering, documentation, fixes, mods, patches, and custom firmware for the Roland TR-8S.

> Independent, owner-run, Right-to-Repair project. Not affiliated with Roland.
> No firmware, samples, or manufacturer code here — see the publishing policy.

**Status: draft — clean-room notes, evidence-cited.**

See also: [Similar projects](similar-projects.md) — other public reverse-engineering work on
Roland's chip family that we corroborate from and rank.

## Concepts
- [Architecture](concepts/architecture.md)
- [Memory map](concepts/memory-map.md)
- [Boot and bring-up](concepts/bring-up.md) — power-on-to-runtime overview; start here
- [RTOS](concepts/rtos.md)
- [Boot](concepts/boot.md)
- [Scope &amp; ceiling](concepts/scope-and-ceiling.md)
- [Safety model](concepts/safety-model.md)
- [Version history](concepts/version-history.md)
- [Firmware image &amp; encryption](concepts/firmware-image-and-encryption.md)

## DSP — the voice engine &amp; toolkit
- [Overview](dsp/index.md) — the voice DSP and the public toolkit, start here
- [Architecture](dsp/architecture.md) — a free-running, statically-scheduled processor
- [Instruction set](dsp/instruction-set.md) — what the operation classes compute
- [The toolkit](dsp/toolkit.md) — the `src/dsp` toolchain, stage by stage, and the seal
- [Writing a voice](dsp/writing-a-voice.md) — a signal to microcode, offline
- [Roadmap &amp; status](dsp/roadmap.md) — done, deferred, and the ceiling

## Guides
- [Safety and recovery](guides/safety-and-recovery.md)
- [Bring your own files](guides/bring-your-own-files.md)
- [Artifact catalog](guides/artifact-catalog.md)
- [Running the emulator](guides/emulator.md)
- [Tools and code](guides/tools-and-code.md)
- [Update procedure](guides/update-procedure.md)
- [Methodology](guides/methodology.md)
- [The SysEx monitor](guides/monitor.md)
- [The USB diagnostic firmware](guides/usbdiag.md)
- [Writing a bare-metal firmware](guides/bare-metal-firmware.md)

## Analysis — file formats
- [.t8p container](analysis/formats/t8p-container.md)
- [Backup container](analysis/formats/backup-container.md)
- [Pattern record](analysis/formats/pattern-record.md)
- [Kit / Tone / PCMT records](analysis/formats/kit-tone-pcmt-records.md)
- [TSV export](analysis/formats/tsv-export.md)
- [Parameter enumerations](analysis/formats/parameter-enums.md)
- [WAVE samples](analysis/formats/wave-samples.md)
- [Init / parameter file](analysis/formats/init-param.md)

## Analysis — firmware internals
- [Export path](analysis/internals/export-path.md)
- [Import path](analysis/internals/import-path.md)
- [Section engine](analysis/internals/section-engine.md)
- [SysEx](analysis/internals/sysex.md)
- [Step clock](analysis/internals/step-clock.md)
- [Parameters](analysis/internals/parameters.md)
- [Sample playback](analysis/internals/sample-playback.md)
- [RTOS tasks](analysis/internals/rtos-tasks.md)
- [Page system &amp; input dispatch](analysis/internals/page-system.md)
- [Version feature map](analysis/internals/version-feature-map.md)
- [Sub-CPU](analysis/internals/sub-cpu.md)
- [Recovery updater](analysis/internals/recovery-updater.md)
- [Debug menu](analysis/internals/debug-menu.md)
- [Preset loading](analysis/internals/preset-loading.md)
- [Call graph coverage](analysis/internals/call-graph-coverage.md)
- [TCM module](analysis/internals/tcm-module.md)
- [Kernel time](analysis/internals/kernel-time.md)
- [Interrupt dispatch](analysis/internals/interrupt-dispatch.md)
- [On-chip peripheral blocks](analysis/internals/peripheral-blocks.md)
- [File I/O layer](analysis/internals/file-io.md)

## Reconciliation
- [Open questions &amp; reconciled contradictions](analysis/open-questions.md)
