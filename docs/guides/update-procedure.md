---
title: Update procedure
summary: "How the unit takes a system update over USB: entering update mode, the staging volume, the SD-card caveat, and what to expect while it installs."
status: draft
sources:
  - observations on real hardware while developing this project
  - the manufacturer's published update instructions
parent: Guides
nav_order: 6
---

# Update procedure

This is the manufacturer's normal update path, as observed on a real unit. It is also the recovery
path described in [Safety and recovery](safety-and-recovery.md), so it is worth knowing before you
need it. It applies to an update file you obtained yourself; see
[Bring your own files](bring-your-own-files.md).

## Steps

1. **Remove the SD card.** With a card inserted, the unit ignores the USB staging volume and reports
   that there is no update file, whatever you stage. This is the most common reason an update
   appears to be "not found". **Observed.**
2. **Enter update mode.** Hold the panel's shift control while powering on. The screen shows an
   update banner. This mode does not depend on the stored application, so it is reachable even when
   the application will not start. **Observed.**
3. **Connect USB.** The unit presents a small FAT volume named after the device (roughly ten
   megabytes, far too small for samples). That is the staging volume, not the SD card.
4. **Copy the update file** onto the volume as `TR8S_UP.BIN`. Copy exactly one file.
5. **Finish the transfer and disconnect.** The update starts when the host releases the volume
   (unmount or eject, then unplug). Let it run to the completion message; do not power off.

## Things that go wrong

- **Powering the medium down on eject** can make the unit drop the staged file. Prefer a plain
  unmount, wait for the host to report it done, then unplug. **Observed**; the mechanism is unknown.
- **Wrong volume.** A large volume, or one that is not FAT, is not the staging volume. Check the
  size before you copy anything.
- **Truncated copy.** The file is roughly 3.5 to 4 MB. If the size on the volume differs from the
  source, copy again and compare checksums against the [artifact manifest](artifact-catalog.md).
- **A modified file that installs but does not start.** The update can finish normally and the unit
  then stop at its version screen. Update mode is still reachable, and the stock file restores the
  unit. See [Safety and recovery](safety-and-recovery.md).

## What an update does and does not touch

The updater itself lives in the unit's ROM, outside the application image, so how it validates a
file cannot be read from the image alone. One observation: a normal update carrying factory preset
data did not replace an owner's custom kit (see [Preset loading](../analysis/internals/preset-loading.md)),
but why is unsettled. Keep a backup of your own data on an SD card first either way. See
[Open questions](../analysis/open-questions.md).
