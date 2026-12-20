---
title: Writing a bare-metal firmware
summary: "How we built and ran a 100%-own bare-metal firmware on the TR-8S — our own reset entry at 0x60000000 driving the LCD with no Roland code executing — including the graft-replace ladder that made a blind bring-up observable, the full panel bring-up as register facts, and our complete source."
status: draft
sources:
  - our own bare-metal firmware source (this repo's custom-firmware tree)
  - clean-room reconstruction of the v3.00 boot and panel bring-up (addresses + register facts only)
  - on-hardware results on the author's own unit
parent: Guides
nav_order: 8
---

# Writing a bare-metal firmware

This is the long-form account of getting a **100%-own firmware** to run on a TR-8S: our own
reset entry at `0x60000000`, our own driver, the letters `HELLO` on the front-panel LCD, with
**no Roland kernel or application code executing at all**. It is a right-to-repair demonstration
on the author's own unit — proof that the machine will run code you wrote from scratch.

Everything here is our own work or clean-room fact. The firmware source is ours and is shown in
full. Where the stock firmware is involved we name the routine, give its address, and state **what
it does and which hardware registers it touches** — never Roland's program text. The packaging
step that makes an image bootable (the update container's payload transform) is deliberately out
of scope on this page; see [Firmware update container and
encryption](../concepts/firmware-image-and-encryption.md) for the container format.

> **Recoverable throughout.** A bad application image never bricks the unit: the first-stage
> loader and its recovery bank are untouched by an application-slot flash, and re-flashing the
> stock update restores normal operation. See [Safety and recovery](safety-and-recovery.md).

## 1. What "bare metal" means here, and what runs before us

A TR-8S update image is an application that is loaded to **`0x60000000`** and entered there. The
mask boot ROM and the first-stage loader run first, on every power-on: they bring up the PLL and
clocks, initialise the external SDRAM, then copy the application into SDRAM and branch to its
entry. By the time our code runs, **the core clocks and SDRAM are already live** — we inherit a
running CPU, not a cold die. The full chain is in [Boot and bring-up](../concepts/bring-up.md).

So "bare metal" here means: we replace the *application* entirely. The stock application image
begins with a **reset stub** (our name: `reset_entry`) at `0x60000000` that builds the µT-Kernel
into tightly-coupled memory and starts the RTOS. Our image begins, at the same address, with our
own reset entry that sets the stack and calls straight into our C — no kernel, no tasks, no
Roland code. (A truly cold boot — replacing the first-stage loader itself — is a separate, higher
layer we do not touch.)

### The entry contract

The loader branches to the application's **first instruction** at `0x60000000` (with the Thumb
bit set). It does *not* read a vector table there — the stock image likewise begins with code at
offset 0, not a vector table. Our image satisfies the same contract: the first bytes at
`0x60000000` are our reset entry's code. That one fact — *code at offset 0, entered directly* — is
all the loader requires of the application's shape.

## 2. The problem: a blind bring-up

Our first approach was the obvious one: write a small image, flash it, look at the screen. It
failed about thirteen times in a row — every image produced a **dark, silent panel** and a frozen
unit. The screen is the only output a halted bare image has, and a dark screen tells you nothing:
you cannot tell *code never ran* from *code ran but the panel bring-up was wrong* from *the panel
is lit but we wrote garbage*. There is no serial console, no debugger header exposed, and a
power-cycle (the only way out of a freeze) wipes any RAM breadcrumb you might have left. Each
attempt cost a flash and returned one bit — "still dark" — that did not say why.

The breakthrough was to stop flashing blind images and instead make the bring-up **observable**,
by borrowing the stock firmware's own working boot as scaffolding.

## 3. The graft-replace ladder

The stock firmware boots to a working panel (the version/splash screen). That working boot is a
sequence of stages: clocks are already up, then the application turns on board power rails,
configures pins, opens the LCD's serial channel, initialises the LCD controller, and draws the
splash. **Each of those stages is a function call in the stock image.**

The idea: hook the stock boot at a chosen call site, hand control to a small piece of **our** code
that does that stage (and everything after) *our way*, draw `HELLO`, and then halt. Because every
stage before the hook is still the stock firmware's — known-good — the screen becomes a precise
oracle:

- **`HELLO` appears** → our code owns that stage and every stage after it, correctly.
- **blank** → our replacement for that stage is wrong, and nothing earlier is to blame.

Then move the hook **one stage earlier** and repeat. Each rung down the ladder transfers one more
boot stage from Roland's code to ours, with the screen confirming correctness at every step. When
the hook reaches the very first thing the application does, the next step off the bottom of the
ladder is a from-scratch image — and by then every stage it must perform has already been proven
in isolation.

### How a hook is placed

The stock boot stages are reached by **branch instructions** (Thumb-2 `BL`, and at the kernel
hand-off a wide `B.W`). A hook replaces one such branch's 4 bytes with a branch to a **code cave**
— unused space inside the image — that holds our stage code. We verify the original branch decodes
to the expected stock target before repointing it, change nothing else, and emulate the patched
image before it is ever flashed. The patch is minimal: exactly the 4 branch bytes plus the cave.

`BL` (Thumb-2 T1) and `B.W` (T4) share the same offset fields and differ only in one opcode bit of
the second halfword (`0xD000` vs `0x9000`), so the same displacement maths encodes either; our
cave never returns, so replacing a `B.W` hand-off with a branch to the cave is safe.

## 4. The ladder in practice

All addresses are in the decrypted v3.00 application image. The stock application's start (our
name: `app_entry`) is at `0x60000658`; it performs two short delays, then the stage calls below.

| Rung | Hook site | Stock branch → | Our code replaces | Result |
|------|-----------|----------------|-------------------|--------|
| A | `0x600006AA` | splash draw | draw `HELLO` after stock bring-up | `HELLO` |
| B | `0x600006A6` | `0x60000774` (panel/ch7 bring-up) | our LCD channel + controller bring-up | `HELLO` |
| C | `0x6000066C` | `0x6005059A` (first board rail switch) | our board-rail + channel + controller bring-up | `HELLO` |
| D | `0x6000013A` | `0x60079762` (kernel hand-off, `B.W`) | **everything** — kernel skipped entirely | `HELLO` |
| — | `0x60000000` | *(from-scratch image)* | our reset entry + driver | `HELLO` |

What each rung established:

- **Rung A** — our byte-send protocol and LCD-controller init draw real characters on the live
  panel (the stock firmware had already brought everything up). Our *controller* code is correct.
- **Rung B** — replacing the stock **panel/channel bring-up** (`0x60000774`) with ours: our serial
  channel setup is correct, not just the controller writes.
- **Rung C** — replacing the stock **board rail switching** (`0x6005059A`) with ours: our code now
  also turns on the board power/peripheral domains. **This is the rung that found the bug** (below).
- **Rung D** — hooking the reset stub's **hand-off into the kernel** (`0x60079762`): the kernel
  never starts. Only the reset stub's CPU setup ran before our code, and `HELLO` still appeared.
  **No Roland runtime is load-bearing for the panel.** Bare metal is viable.
- **From scratch** — a standalone image whose first instruction at `0x60000000` is our own reset
  entry. `HELLO`. Goal reached.

### What the stock stages do (clean-room)

The two stock stages our code took over, described by address, behaviour, and the registers they
touch — the facts a from-scratch firmware needs, without the stock program text.

**`board_rail_switch` at `0x6005059A`** — takes `(index, state)`. The application calls it for
indices 0..6 with `state = 1`. For `state = 1` it writes `0x800` to the selected rail's
pin-configuration register and **clears** that rail's enable bit in a GPIO control register (for
`state = 0` it would set the bit). The seven rails, as (config-write, enable-bit-cleared):

| idx | config register ← `0x800` | enable bit cleared |
|-----|---------------------------|--------------------|
| 0 | `0x400266C8` | `0x40026248` bit 14 |
| 1 | `0x400266CC` | `0x40026248` bit 15 |
| 2 | `0x400266C4` | `0x40026248` bit 13 |
| 3 | `0x4002668C` | `0x40026228` bit 11 |
| 4 | `0x40026680` | `0x40026228` bit 8 |
| 5 | `0x400267E8` | `0x40026260` bit 10 |
| 6 | `0x400267EC` | `0x40026260` bit 11 |

**`0x600506E2`** — called with argument 0. It sets bit 20 of `0x40026218` and writes `0x800` to
`0x40026550`. These are the same GPIO controller as the rails; together with `board_rail_switch`
they are the board's power/peripheral-domain enables.

**The reset stub (`reset_entry`) at `0x60000000`**, up to the kernel hand-off we hooked: it runs a
list of DMA copy/fill transfers that build the kernel image into tightly-coupled memory (not
needed by a kernel-less image), sets the main stack pointer to `0x01050800`, calls a short
pre-main CPU-configuration routine (core control registers only — no clock, SDRAM, or peripheral
setup), writes a heap descriptor, and finally branches into the kernel. Our rung-D hook replaced
that final branch; our from-scratch reset entry replaces the whole stub, keeping only the one part
that matters to us — setting the stack pointer.

## 5. The panel bring-up, stage by stage

This is the complete sequence our `app_main` performs, in order. The register values are hardware
facts (what the panel needs), recovered from the stock boot and confirmed on hardware.

1. **Mask interrupts.** We install no vector table of our own and never return, so interrupts are
   masked once at entry.
2. **Board rails** (`rail_init`, the table in §4): the seven rail writes plus the `0x600506E2`
   pair. This powers the panel's domain. *This is the step the early blind images lacked.*
3. **LCD serial-channel clock gate:** `0x40029504 := 3`. The LCD hangs off serial **channel 7**,
   whose register block is based at `0x40022C00`. This gate must be on before the channel is
   touched.
4. **DMA request-mux:** `0x40028210 := 0xB6`. Routes the channel's DMA request line (the stock
   path uses DMA for bulk transfers; our character writes are programmed I/O, but we replay the
   write for fidelity).
5. **Pin multiplexing** (`pfc_replay`): the full pin-function snapshot for the GPIO/PFC block at
   `0x40026000`, including the channel-7 serial pins and the command/data select line. Shown in
   full in §6.
6. **Serial channel 7 setup** (`ch7_init`): configure and enable the SCI-class byte channel at
   `0x40022C00` (see the code for the exact register order).
7. **LCD controller init** (`lcd_init`): the ST7036/SPLC792-class init list (function-set,
   bias/oscillator, contrast, follower, on/off, clear-equivalent).
8. **Draw** (`draw_hello`): set DDRAM address `0x80` (row 0, col 0), then send the data bytes for
   `HELLO`.

### The byte protocol and the select line

The panel is a 16×2 character module on a byte-serial channel. To send one byte: wait for the
channel's transmit-FIFO level at `base+0x18` to fall to `<= 0x3C`, write the byte to `base+0x08`,
then wait for status bits 8 and 9 at `base+0x04`. Command vs data is chosen by **bit 29 of
`0x40026218`** (0 = command, 1 = data) before each byte.

## 6. The code

The entire firmware is two files: the reset entry (assembly) and the driver (C). Nothing else runs
on the SoC.

### Reset entry

```asm
/* crt0_standalone.s -- reset entry for a 100%-own standalone image. */
    .syntax unified
    .cpu cortex-m7
    .thumb
    .section .text.crt0,"ax",%progbits
    .global _reset
    .thumb_func
_reset:
    cpsid   i                       @ mask interrupts (no vector table of our own yet)
    ldr     sp, =0x01050800         @ set the main stack (mirrors the stock stub's known-good top)
    bl      app_main
.Lhang:
    b       .Lhang
    .ltorg
```

The stack top `0x01050800` is the value the stock reset stub installs; our deeper call tree needs
a valid stack, so we set the same one rather than trust whatever the loader left.

### Driver

```c
#include <stdint.h>

#define REG(a)   (*(volatile uint32_t *)(uint32_t)(a))
#define SEL      0x40026218u   /* command/data select; bit 29: 0 = command, 1 = data */
#define SEL_BIT  0x20000000u
#define CH7      0x40022C00u   /* LCD serial channel 7 base */
#define TX_EN    0x00000400u   /* channel 7 TX-enable (bit 10) */
#define POLL_MAX 2000000u      /* bounded spins: a wrong cold bring-up can never hard-hang */

#include "pfc_table.h"         /* pfc_replay(): full pin-function snapshot, below */

static void dsb(void)   { __asm__ volatile("dsb sy" ::: "memory"); }
static void irq_off(void) { __asm__ volatile("cpsid i" ::: "memory"); }
static void delay(volatile uint32_t n) { while (n--) __asm__ volatile(""); }

static void send_byte(uint8_t b)
{
    uint32_t g = POLL_MAX;
    while ((uint8_t)REG(CH7 + 0x18) > 0x3C && g--) { }   /* wait TX-FIFO level */
    REG(CH7 + 0x08) = b;                                 /* write the byte     */
    g = POLL_MAX; while (!(REG(CH7 + 0x04) & 0x100) && g--) { }  /* status bit 8 */
    g = POLL_MAX; while (!(REG(CH7 + 0x04) & 0x200) && g--) { }  /* status bit 9 */
}

static void lcd_cmd(uint8_t b)  { REG(SEL) = REG(SEL) & ~SEL_BIT; send_byte(b); }
static void lcd_data(uint8_t b) { REG(SEL) = REG(SEL) |  SEL_BIT; send_byte(b); }

static void ch7_init(void)
{
    REG(CH7 + 0x00) = 0xFFFF8000u;
    REG(CH7 + 0x14) = 0x0000000Cu;
    REG(CH7 + 0x14) = 0x00000001u;
    REG(CH7 + 0x18) = 0x00002000u;
    REG(CH7 + 0x04) = 0x00000000u;
    REG(CH7 + 0x0C) = 0x00000167u;
    REG(CH7 + 0xD0) = 0x00000005u;
    REG(CH7 + 0xC0) = 0x00000001u;
    REG(CH7 + 0x00) = 0x00000147u;
    { uint32_t g = POLL_MAX; while ((REG(CH7 + 0x14) & TX_EN) && g--) REG(CH7 + 0x14) &= ~TX_EN; }
    REG(CH7 + 0x14) |= TX_EN;
}

static void lcd_init(uint8_t contrast)   /* ST7036/SPLC792-class init list */
{
    lcd_cmd(0x38); lcd_cmd(0x39); lcd_cmd(0x14);
    lcd_cmd(0x70 | (contrast & 0x0F));            /* contrast low nibble  */
    lcd_cmd(0x5C | ((contrast >> 4) & 0x03));     /* contrast high + power */
    lcd_cmd(0x6B);                                /* follower control     */
    delay(400000);
    lcd_cmd(0x38); lcd_cmd(0x06); lcd_cmd(0x0C); lcd_cmd(0x38);
    delay(100000);
}

static void draw_hello(void)
{
    lcd_cmd(0x80);                                /* DDRAM addr 0 (row 0, col 0) */
    for (const char *p = "HELLO"; *p; ++p)
        lcd_data((uint8_t)*p);
}

/* Board power / peripheral-domain enables: the stock board_rail_switch(0..6, 1)
 * and 0x600506E2(0) sequence (see the register table in the guide). */
static void rail_init(void)
{
    REG(0x400266C8u) = 0x800u; REG(0x40026248u) &= ~0x00004000u; /* rail 0 */
    REG(0x400266CCu) = 0x800u; REG(0x40026248u) &= ~0x00008000u; /* rail 1 */
    REG(0x400266C4u) = 0x800u; REG(0x40026248u) &= ~0x00002000u; /* rail 2 */
    REG(0x4002668Cu) = 0x800u; REG(0x40026228u) &= ~0x00000800u; /* rail 3 */
    REG(0x40026680u) = 0x800u; REG(0x40026228u) &= ~0x00000100u; /* rail 4 */
    REG(0x400267E8u) = 0x800u; REG(0x40026260u) &= ~0x00000400u; /* rail 5 */
    REG(0x400267ECu) = 0x800u; REG(0x40026260u) &= ~0x00000800u; /* rail 6 */
    REG(0x40026218u) |= (1u << 20);                              /* 0x600506E2 */
    REG(0x40026550u) = 0x800u;
    dsb();
}

void app_main(void)
{
    irq_off();
    rail_init();                   /* board power / peripheral domains        */
    REG(0x40029504u) = 0x3u;       /* channel-7 serial clock gate             */
    REG(0x40028210u) = 0xB6u;      /* channel-7 DMA request-mux               */
    dsb();
    pfc_replay();                  /* pin multiplexing (full snapshot below)  */
    ch7_init();                    /* serial channel 7                        */
    lcd_init(0x26);                /* LCD controller                          */
    for (;;) { draw_hello(); delay(150000u); }   /* hold HELLO on screen      */
}
```

### Pin multiplexing

The pin-function snapshot for the `0x40026000` GPIO/PFC block. These are the port/pin-mux register
values the stock boot leaves in place for the panel; replaying them drives the channel-7 serial
pins and the command/data select line. (A from-scratch firmware for a different front-panel use
would compute the subset it needs; we replay the whole snapshot for fidelity.)

```c
/* Full pin-function snapshot for the 0x40026000 GPIO/PFC block. */
static void pfc_replay(void) {
    REG(0x40026000u) = 0x00000031u; REG(0x40026004u) = 0x00000010u;
    REG(0x40026008u) = 0x00000001u; REG(0x40026010u) = 0x00000001u;
    REG(0x40026040u) = 0x00000004u; REG(0x40026048u) = 0x00000001u;
    REG(0x40026204u) = 0x03FFDC0Fu; REG(0x40026208u) = 0x000021C0u;
    REG(0x4002620Cu) = 0x00002DDFu; REG(0x40026214u) = 0x0000086Du;
    REG(0x40026218u) = 0x2E100000u; REG(0x4002621Cu) = 0xFEFF0B01u;
    REG(0x40026224u) = 0x000001FFu; REG(0x40026228u) = 0x00000007u;
    REG(0x40026234u) = 0x0000FFFFu; REG(0x40026244u) = 0x0000003Fu;
    REG(0x40026254u) = 0x3F800000u; REG(0x4002625Cu) = 0x0000FFFFu;
    REG(0x40026264u) = 0x0000138Fu;
    REG(0x40026410u) = 0x00000800u; REG(0x40026414u) = 0x00000801u;
    REG(0x40026418u) = 0x00000801u; REG(0x4002641Cu) = 0x00000801u;
    REG(0x40026420u) = 0x00000801u; REG(0x40026424u) = 0x00000800u;
    REG(0x40026434u) = 0x00000800u; REG(0x40026450u) = 0x00000001u;
    REG(0x40026454u) = 0x00000001u; REG(0x40026458u) = 0x00000001u;
    REG(0x4002645Cu) = 0x00000001u; REG(0x40026460u) = 0x00000001u;
    REG(0x40026464u) = 0x00000001u; REG(0x40026468u) = 0x00000001u;
    REG(0x4002646Cu) = 0x00000001u;
    REG(0x40026470u) = 0x00000C01u; REG(0x40026474u) = 0x00000C01u;
    REG(0x40026478u) = 0x00000C01u; REG(0x4002647Cu) = 0x00000C01u;
    REG(0x40026480u) = 0x00000C01u; REG(0x40026484u) = 0x00000C01u;
    REG(0x40026488u) = 0x00000800u; REG(0x4002648Cu) = 0x00000800u;
    REG(0x40026490u) = 0x00000800u; REG(0x40026498u) = 0x00000006u;
    REG(0x4002649Cu) = 0x00000804u; REG(0x400264A0u) = 0x00000800u;
    REG(0x400264A4u) = 0x00000800u;
    REG(0x400264B0u) = 0x00000C01u; REG(0x400264B4u) = 0x00000C01u;
    REG(0x400264B8u) = 0x00000C01u; REG(0x400264BCu) = 0x00000C01u;
    REG(0x400264C0u) = 0x00000C01u; REG(0x400264C4u) = 0x00000C01u;
    REG(0x400264C8u) = 0x00000C01u; REG(0x400264CCu) = 0x00000C01u;
    REG(0x400264D0u) = 0x00000C01u; REG(0x400264D4u) = 0x00000C01u;
    REG(0x400264D8u) = 0x00000C01u; REG(0x400264DCu) = 0x00000C01u;
    REG(0x400264E0u) = 0x00000C01u; REG(0x400264E4u) = 0x00000C01u;
    REG(0x400264E8u) = 0x00000C01u; REG(0x400264ECu) = 0x00000C01u;
    REG(0x40026500u) = 0x00000C01u; REG(0x40026504u) = 0x00000C01u;
    REG(0x40026508u) = 0x00000C01u; REG(0x4002650Cu) = 0x00000C01u;
    REG(0x40026510u) = 0x00000C01u; REG(0x40026514u) = 0x00000C01u;
    REG(0x40026518u) = 0x00000C01u; REG(0x4002651Cu) = 0x00000C01u;
    REG(0x40026520u) = 0x00000C01u; REG(0x40026524u) = 0x00000C01u;
    REG(0x40026528u) = 0x00000C01u; REG(0x4002652Cu) = 0x00000C01u;
    REG(0x40026530u) = 0x00000C01u; REG(0x40026534u) = 0x00000C01u;
    REG(0x40026538u) = 0x00000C01u; REG(0x4002653Cu) = 0x00000C01u;
    REG(0x40026550u) = 0x00000800u; REG(0x4002655Cu) = 0x00000806u;
    REG(0x40026560u) = 0x00000800u; REG(0x40026564u) = 0x00000800u;
    REG(0x40026568u) = 0x00000800u; REG(0x4002656Cu) = 0x00000800u;
    REG(0x40026570u) = 0x00000806u; REG(0x40026574u) = 0x00000800u;
    REG(0x40026578u) = 0x00000803u; REG(0x4002657Cu) = 0x00000803u;
    REG(0x40026580u) = 0x00000C01u; REG(0x40026584u) = 0x00000C01u;
    REG(0x40026588u) = 0x00000C01u; REG(0x4002658Cu) = 0x00000C01u;
    REG(0x40026590u) = 0x00000C01u; REG(0x40026594u) = 0x00000C01u;
    REG(0x40026598u) = 0x00000C01u; REG(0x4002659Cu) = 0x00000C01u;
    REG(0x400265A0u) = 0x00000C01u; REG(0x400265A4u) = 0x00000C01u;
    REG(0x400265B0u) = 0x00000C01u; REG(0x400265B4u) = 0x00000C01u;
    REG(0x400265B8u) = 0x00000C01u; REG(0x400265BCu) = 0x00000C01u;
}
```

## 7. Building, emulating, flashing

The build is small and fully scripted: compile the reset entry and the driver, link them flat at
`0x60000000`, and `objcopy` to a raw binary. The image is then **emulated before it is ever
flashed** — a Unicorn model of the serial channel checks that the byte stream the driver emits is
exactly the controller init list followed by `HELLO`, so a logic error is caught on the host, not
on the device. See [The emulator](emulator.md).

The emulated image is then placed into the application slot of an update container and flashed via
the normal update procedure ([Update procedure](update-procedure.md)). The container format is
documented in [Firmware update container and
encryption](../concepts/firmware-image-and-encryption.md).

### No key is needed to run your own code

The container's application descriptor carries a **crypto-control word**. When its low byte is
**zero**, the first-stage loader treats the payload as **plaintext** and loads it to `0x60000000`
directly — **no decryption, no key involved**. A from-scratch image is our own plaintext, so it
ships keyless: the only fields the container must get right are the payload **size**, the
descriptor **entry** (`0x60000000`), and a plaintext **CRC-32** over the payload — all mechanical,
none requiring any Roland key.

This was confirmed on hardware: the same bare-metal image was flashed **both** as a plaintext
(keyless) container **and** as an encrypted one, and both booted and drew `HELLO`. So **running a
100%-own firmware needs no decryption key at all.** (A key is only relevant if you want to *read or
modify Roland's own* encrypted image — a different activity, out of scope here.)

The earlier belief that a plaintext image "would be decrypted into garbage and never boot" was
wrong: the keyless loads that failed early on failed for the same reason the encrypted ones did —
they were missing the board-rail stage (§8) — not because of the crypto-control word.

Two safety habits are built into the firmware itself:

- **Every poll loop is bounded** (`POLL_MAX`). A wrong bring-up can leave a status bit never
  asserting; an unbounded wait would hard-hang. Bounded spins mean the worst case is a wrong
  character, not a dead CPU you cannot reason about.
- **The image halts** after drawing. With no Roland power-management running, the unit will not
  respond to the power button — pulling the cable is expected, not a fault.

## 8. The bug, and why it hid for thirteen flashes

The thing the early blind images were missing was **`rail_init`** — the board power/peripheral
domain enables (§4). The LCD controller writes, the serial-channel setup, and the pin multiplexing
were all correct from early on; we had even confirmed them on a warm (stock-booted) unit, where
they drove the panel. But on a cold boot the panel's power domain was never enabled, so none of the
correct downstream writes reached a powered panel — a dark screen that looked identical to "code
never ran."

We only learned that stage existed at **rung C**, when replacing the stock `board_rail_switch`
calls with our own was the change that kept `HELLO` on the screen. A warm unit hid the bug (the
domain was already on); a blind cold flash could not point at it (one dark-screen bit for every
possible cause at once). The ladder is what turned "it's dark" into "the rail stage is the one you
are missing."

## 9. Where this goes

With a reset entry, a stack, and a working panel that are all ours, the application layer is open:
read the front-panel buttons and encoders, drive the LEDs, build a small event loop, and grow a
real runtime underneath it — all in code you wrote, on hardware you own. The boot-chain layer
below the application (the first-stage loader) is a separate, higher bar and is not touched here.

See also [Boot and bring-up](../concepts/bring-up.md), [Memory map](../concepts/memory-map.md),
[Methodology](methodology.md), and [Safety and recovery](safety-and-recovery.md).
