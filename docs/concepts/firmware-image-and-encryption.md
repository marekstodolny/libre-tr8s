---
title: Firmware update container and encryption
summary: How the TR-8S update file is packaged, that its application payload is encrypted, and this project's clean-room, no-keys stance on it.
status: draft
sources:
  - project working notes (BYOF)
parent: Concepts
nav_order: 9
---

# Firmware update container and encryption

This page describes, at a documentation level, how a TR-8S firmware **update file** is packaged
and the fact that its application payload is encrypted. It intentionally contains **no keys and
no extraction method** — see [Keys and legal boundary](#keys-and-the-legal-boundary).

## The update container

A TR-8S firmware update is a **tar-style container** holding a small number of members:

- an **encrypted application member** (the ARM application image, "App1");
- a **parameter member**;
- supporting members (headers / checksums).

Our tooling can **unpack, patch, re-encrypt, and repack** such a file, and a *no-change rebuild*
comes out **byte-identical** to the manufacturer's original. That byte-exact round trip is how we
validate that the container layout and every checksum field are understood — **without ever
redistributing the file itself**.

## It is encrypted (and integrity-checked)

The application payload is **encrypted**, and the update carries integrity checksums. So a plain
read of the update file does not reveal the ARM image; the image we analyse is the *decrypted*
application, which an owner produces from their own update file.

## Bring Your Own Firmware

This repository holds **no firmware** — encrypted or decrypted — and **no keys**. Every tool here
operates on a file **you** supply from your own unit's update, decrypted on your side. Nothing in
this project distributes, reproduces, or is required to reproduce Roland's protected content.
(See `PUBLISHING-POLICY.md`.)

## Keys and the legal boundary

The firmware's encryption is an **effective technical protection measure**. In the EU, your rights
to study, repair, and adapt software you own (Directive 2009/24/EC) are strong, but **circumventing
a technical protection measure is governed separately and more strictly** (Directive 2001/29/EC,
Art. 6). This project stays on the **documentation and interoperability** side of that line.

What can be said at a documentation level, and no more:

- Devices in this **SoC family** have had their firmware-decryption keys **recovered by the wider
  reverse-engineering community** through **hardware-level forensics on related units** (reading
  the key material off the silicon / boot path of a device one physically owns). This is existing,
  publicly-discussed prior art.
- **This repository is not a source of any such key, nor of a method to obtain one.** We do not
  host keys, encrypted or decrypted firmware, or a step-by-step extraction procedure. The project's
  own assessment of key availability is kept in **private working notes** and is not published here.
- Whether *you* may recover or use such a key for your own unit is a decision with legal
  implications under anti-circumvention law in your jurisdiction. Make it yourself, informed, and
  at your own risk.

## Related devices — the same application SoC

The TR-8S's application processor is part of Roland's **BMC / ESC2** SoC and boot-ROM platform,
which is shared across a range of Roland products. Non-exhaustively, the same family includes:

- **MC-101** and **MC-707** grooveboxes
- **Fantom** / **Fantom-0** synthesizers
- **Jupiter-X / Xm**
- **SH-4d**
- **SYSTEM-8** (and SYSTEM-1)

Why this matters for an owner: the firmware-decryption **key table is shared across this SoC
family**, so key material recovered from *any one* of these devices — through the kind of
hardware forensics noted above — decrypts the application payload of the others, the TR-8S
included. That is why the community's key-recovery work on sibling units is what makes the rest
of this project applicable to a TR-8S you own.

As above, this repository still hosts **no key, no ROM dump, and no extraction tooling** — only
the fact that the platform is shared and that recovery is established prior art on related hardware.

## In short

In short: we document **that** the image is encrypted and **that** key recovery is a solved problem
in the community for this hardware family — so an owner understands what is needed to apply the
rest of this project to their own device — while keeping the keys and the extraction recipe out of
this repository entirely.
