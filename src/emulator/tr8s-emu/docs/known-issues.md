# Known issues

In the app, Help > Known Issues opens this page.

Things that look wrong when you run the emulator, what causes them, and whether they matter. You don't need to know the
hardware to read this. Gaps in the sound are listed under [Where the sound stops](hardware.md#where-the-sound-stops), and
drums that differ from a TR-8S under [Compared with a TR-8S](hardware.md#compared-with-a-tr-8s).

| Issue | Do you hear it? | Plan |
| --- | --- | --- |
| [The firmware reports `VerifyDrProg` errors at every start](#the-firmware-reports-verifydrprog-errors-at-every-start) | No | Leave it |
| [The Construct OS breaks up while it plays](#the-construct-os-breaks-up-while-it-plays) | Yes, in the app | Not decided |

## The firmware reports `VerifyDrProg` errors at every start

At power-on the firmware checks part of what it loaded into its audio chips, and the check fails on all six. This is very
likely a small mistake in Roland's firmware, not something missing from the emulator.

### What the check is

The TR-8S has six audio chips, DSP0 to DSP5, which make the drum sounds and effects. Effects like reverb need to play back
sound from a moment ago, so they keep it in **delay memory**. There are two, one small and one large.

Each chip has a table for each memory, saying where to store sound and where to read it back. At power-on the firmware loads
a starting table for the small memory, then reads it back to check that it arrived. That is `VerifyDrProg`. The name
suggests that it checks the chips' programs, but those have a check of their own, `VerifyProg`, which passes.

### What goes wrong

The firmware loads one table and checks the other. In outline, for each chip:

```c
load_table(chip, SMALL, table);         // the firmware passes 0
if (read_table(chip, LARGE) != table)   // the firmware passes 1
    print("DSP%c VerifyDrProg() = NG(1)");
```

Nothing has been written to the large table yet, so the two don't match. There are seven errors: two for DSP1, whose table
has two parts that differ, and one for each of the others.

- **The tables do load.** With that 1 changed to a 0 in a scratch copy of v3.00, all seven errors go away.
- **Roland's MC-101 has the same check, and reads the small table.**
- **It isn't new.** All 13 TR-8S versions we looked at, from 1.02 to 3.00, have the mismatch.

### Does it matter?

No. The firmware prints the errors to a log that the TR-8S doesn't normally show, ignores the result and carries on. The
tables that the reverb and delay use are loaded later, with the kit.

### What we don't know

Nobody has read that log on a real TR-8S. We expect the same seven errors there. If there were none, the emulator would be
missing something the chips do, such as a write to one table also reaching the other. That is unlikely: the firmware later
gives the large table positions that wouldn't fit in the small memory.

### Why we leave it

Hiding the errors would mean altering the firmware as it runs, or making the chips do something we don't think they do. Nobody
would hear a difference.

## The Construct OS breaks up while it plays

[The Construct OS](https://lihuelsosa.com/construct/) runs correctly but not fast enough to be heard live. On a busy M2 Max
it took about 1.8 seconds of work for each second of sound while playing. `tr8s boot … --wav` isn't in a hurry, so what it
records is whole.

v3.00 lets its audio chips make the sound, and its two processor cores sleep most of the time. The Construct OS mixes in
the processor cores: while it plays, the first never rests and the second is busy two thirds of the time. The emulator
carries out their instructions one by one. About a fifth of the work is a loop that looks for something to do, and the rest
makes sound, so leaving out the loop wouldn't be enough. Translating the processor's code to the Mac's own, as is done for
the audio chips, probably would.
