/* monitor -- USB-MIDI SysEx peek/poke/call/dma monitor, in C. Clean-room (our code).
 *
 * C port of the hardware-proven monitor_e18_midi.s. Grafted at the BL in the
 * USB-MIDI receive path (0x60007E18 -> veneer 0x60079B72 -> TCM SysEx dispatch).
 * The repointed BL enters feature_main with the stock register convention:
 *     a0 = SysEx target object   (orig r0)
 *     a1 = device byte           (orig r1)
 *     a2 = F0..F7 frame pointer  (orig r2)
 *     a3 = frame length          (orig r3, already uxth by the caller)
 *     lr = 0x60007E1C            (the instruction after the BL)
 * A monitor frame is handled and answered via the host path; any other frame is
 * passed straight to the stock veneer with the ORIGINAL args, so real DT1/RQ1
 * traffic is byte-for-byte unaffected.
 *
 * Transport envelope (same DT1 framing the host client already speaks):
 *     F0 41 10 00 00 00 45 12 | 7D <subcmd> 00 00 | <nibble payload> | ck | F7
 *     [0]=F0 [1]=41 [7]=12(DT1) [8]=7D(marker) [9]=subcmd
 * Replies: F0 7D <subcmd> <nibble payload> F7 ; refusal: F0 7D 7E F7.
 *
 * Gates (merged superset = the e18_midi base + the core1_aperture read widen):
 *   PEEK read-only : SDRAM, MMIO 0x40000000-0x40060000, TCM, SRAM, CORE1 image
 *                    0x01100000-0x0113C000, DSP aperture 0x41000000-0x42000000
 *   POKE write     : SDRAM, MMIO 0x40000000-0x40060000, SRAM  (never TCM/CORE1/DSP)
 *   CALL exec      : SDRAM, TCM
 *   DMA source     : mask boot ROM 0x01200000-0x012FFFC0 only (DMAC1 ch1 -> SDRAM)
 *
 * Build flag MON_READONLY omits POKE and CALL (read-only monitor).
 */
#include <stdint.h>
#include "stock.h"

/* ---- stock symbols (addresses from the target's symbols.*.ld) -------------- */
STOCK_DECL(msgblock_init);               /* 0x60079906  init(obj) */
STOCK_DECL(host_ctorA);                  /* 0x60079a14  ctorA(obj, buf, len) */
STOCK_DECL(record_init_from_msgblock);   /* 0x60079a1e  ctorB(obj2, obj1) */
STOCK_DECL(host_dispatch);               /* 0x60003970  dispatch(mask, obj2) -> host */
STOCK_DECL(record_release);              /* 0x6007994c  dtor(obj2) */
STOCK_DECL(msgblock_release_079924);     /* 0x60079924  dtor(obj1) */
STOCK_DECL(sysex_dispatch_veneer);       /* 0x60079b72  veneer -> TCM 0x01008754 */

#define MON_VER 0x0320                   /* C monitor, merged gates; PING build marker */

#define REG(a) (*(volatile uint32_t *)(uint32_t)(a))

/* ---- host-path reply: emit a complete F0..F7 buffer to the host ------------ *
 * Mirrors monitor_e18_midi.s midi_send exactly (same six stock calls/order). */
static void midi_send(const uint8_t *buf, int len)
{
    unsigned int obj1[4];
    unsigned int obj2[4];
    STOCK_CALL(msgblock_init,             void, (void *), obj1);
    STOCK_CALL(host_ctorA,                void, (void *, const void *, int), obj1, buf, len);
    STOCK_CALL(record_init_from_msgblock, void, (void *, void *), obj2, obj1);
    STOCK_CALL(host_dispatch,             void, (unsigned int, void *), 0x800u, obj2);
    STOCK_CALL(record_release,            void, (void *), obj2);
    STOCK_CALL(msgblock_release_079924,   void, (void *), obj1);
}

static void send_nak(void)
{
    uint8_t r[4] = { 0xF0, 0x7D, 0x7E, 0xF7 };
    midi_send(r, 4);
}

/* Decode `nbytes` bytes from `2*nbytes` big-endian nibbles at p.
 * Returns 0 and writes *out on success; -1 if any nibble >= 0x10. */
static int decode_be(const uint8_t *p, int nbytes, uint32_t *out)
{
    uint32_t v = 0;
    for (int i = 0; i < nbytes * 2; ++i) {
        uint8_t n = p[i];
        if (n >= 0x10) return -1;
        v = (v << 4) | n;
    }
    *out = v;
    return 0;
}

/* PEEK read gate: return the region's exclusive upper bound, or 0 if addr is
 * not in any allowed read region. */
static uint32_t peek_region_end(uint32_t a)
{
    if (a >= 0x60000000u && a < 0x61000000u) return 0x61000000u; /* SDRAM */
    if (a >= 0x40000000u && a < 0x40060000u) return 0x40060000u; /* MMIO  */
    if (a >= 0x01000000u && a < 0x01050000u) return 0x01050000u; /* TCM   */
    if (a >= 0x20000000u && a < 0x200C0000u) return 0x200C0000u; /* SRAM  */
    if (a >= 0x01100000u && a < 0x0113C000u) return 0x0113C000u; /* CORE1 image */
    if (a >= 0x41000000u && a < 0x42000000u) return 0x42000000u; /* DSP aperture */
    return 0;
}

/* POKE write gate: SDRAM, MMIO, SRAM only. */
static uint32_t poke_region_end(uint32_t a)
{
    if (a >= 0x60000000u && a < 0x61000000u) return 0x61000000u; /* SDRAM */
    if (a >= 0x40000000u && a < 0x40060000u) return 0x40060000u; /* MMIO  */
    if (a >= 0x20000000u && a < 0x200C0000u) return 0x200C0000u; /* SRAM  */
    return 0;
}

static void do_ping(void)
{
    uint8_t hi = (MON_VER >> 8) & 0xFF, lo = MON_VER & 0xFF;
    uint8_t r[7] = { 0xF0, 0x7D,
                     (uint8_t)(hi >> 4), (uint8_t)(hi & 0xF),
                     (uint8_t)(lo >> 4), (uint8_t)(lo & 0xF), 0xF7 };
    midi_send(r, 7);
}

static void do_peek(const uint8_t *f)
{
    uint32_t addr, len;
    if (decode_be(f + 12, 4, &addr)) { send_nak(); return; }
    if (decode_be(f + 20, 2, &len))  { send_nak(); return; }
    if (len > 0x80) { send_nak(); return; }
    uint32_t end = peek_region_end(addr);
    if (!end) { send_nak(); return; }
    if (addr + len < addr || addr + len > end) { send_nak(); return; }

    uint8_t r[4 + 2 * 0x80];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x01;
    const volatile uint8_t *p = (const volatile uint8_t *)(uint32_t)addr;
    for (uint32_t i = 0; i < len; ++i) {
        uint8_t b = p[i];
        r[o++] = (uint8_t)(b >> 4);
        r[o++] = (uint8_t)(b & 0x0F);
    }
    r[o++] = 0xF7;
    midi_send(r, o);
}

#ifndef MON_READONLY
static void do_poke(const uint8_t *f, uint32_t flen)
{
    uint32_t n = (flen - 22) >> 1;        /* 2 nibbles per byte (caller ensured even) */
    if (n > 0x40) { send_nak(); return; }
    uint32_t addr;
    if (decode_be(f + 12, 4, &addr)) { send_nak(); return; }
    uint32_t end = poke_region_end(addr);
    if (!end) { send_nak(); return; }
    if (addr + n < addr || addr + n > end) { send_nak(); return; }
    /* validate every data nibble before the first store */
    for (uint32_t i = 0; i < n * 2; ++i)
        if (f[20 + i] >= 0x10) { send_nak(); return; }
    volatile uint8_t *p = (volatile uint8_t *)(uint32_t)addr;
    for (uint32_t i = 0; i < n; ++i)
        p[i] = (uint8_t)((f[20 + 2 * i] << 4) | f[20 + 2 * i + 1]);
    /* ACK: F0 7D 02 <4 nibbles of N> F7 */
    uint8_t r[8] = { 0xF0, 0x7D, 0x02,
                     (uint8_t)((n >> 12) & 0xF), (uint8_t)((n >> 8) & 0xF),
                     (uint8_t)((n >> 4) & 0xF),  (uint8_t)(n & 0xF), 0xF7 };
    midi_send(r, 8);
}

static void do_call(const uint8_t *f)
{
    uint32_t addr, a0, a1, a2, a3;
    if (decode_be(f + 12, 4, &addr)) { send_nak(); return; }
    if (decode_be(f + 20, 4, &a0))   { send_nak(); return; }
    if (decode_be(f + 28, 4, &a1))   { send_nak(); return; }
    if (decode_be(f + 36, 4, &a2))   { send_nak(); return; }
    if (decode_be(f + 44, 4, &a3))   { send_nak(); return; }
    int ok = (addr >= 0x60000000u && addr < 0x61000000u) ||
             (addr >= 0x01000000u && addr < 0x01050000u);
    if (!ok) { send_nak(); return; }
    uint32_t (*volatile fn)(uint32_t, uint32_t, uint32_t, uint32_t) =
        (uint32_t (*)(uint32_t, uint32_t, uint32_t, uint32_t))(void *)(uint32_t)(addr | 1u);
    uint32_t ret = fn(a0, a1, a2, a3);
    uint8_t r[12];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x03;
    for (int sh = 28; sh >= 0; sh -= 4)
        r[o++] = (uint8_t)((ret >> sh) & 0xF);
    r[o++] = 0xF7;
    midi_send(r, o);
}
#endif /* !MON_READONLY */

static void do_dma(const uint8_t *f)
{
    uint32_t src;
    if (decode_be(f + 12, 4, &src)) { send_nak(); return; }
    if (src < 0x01200000u || src > 0x012FFFC0u) { send_nak(); return; }

    /* DMAC1 ch1: stage 64 bytes src -> SDRAM bounce 0x60B80000 */
    REG(0x40001000) |= 0x80000000u;          /* channel enable (leave if already set) */
    REG(0x40001028) = src;                    /* source */
    REG(0x4000102C) = 0x60B80000u;            /* dest: SDRAM bounce */
    REG(0x40001024) = 0x18000000u;            /* config: 64-byte burst */
    REG(0x40001020) = 0xA0FF0000u;            /* trigger */
    __asm__ volatile("dsb sy" ::: "memory");

    uint32_t status = 0;                       /* 0 = timeout, 1 = ok */
    for (uint32_t t = 0x00200000u; t; --t) {
        if (((REG(0x40001024) >> 16) & 7u) == 5u) { status = 1; break; }
    }

    uint8_t r[5 + 128 + 1];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x04;
    r[o++] = (uint8_t)((status >> 4) & 0xF);
    r[o++] = (uint8_t)(status & 0xF);
    const volatile uint8_t *p = (const volatile uint8_t *)0x60B80000u;
    for (int i = 0; i < 64; ++i) {
        uint8_t b = p[i];
        r[o++] = (uint8_t)(b >> 4);
        r[o++] = (uint8_t)(b & 0x0F);
    }
    r[o++] = 0xF7;
    midi_send(r, o);
}

/* Is this a monitor frame? returns subcmd (0..4) or -1. */
static int monitor_subcmd(const uint8_t *f, uint32_t len)
{
    if (len < 14) return -1;
    if (f[0] != 0xF0 || f[1] != 0x41 || f[7] != 0x12 || f[8] != 0x7D) return -1;
    uint8_t sc = f[9];
    if (sc <= 0x04) return sc;
    return -1;
}

void feature_main(unsigned int a0, unsigned int a1, unsigned int a2, unsigned int a3)
{
    const uint8_t *f = (const uint8_t *)(uint32_t)a2;
    uint32_t len = a3;
    int sc = monitor_subcmd(f, len);

    if (sc >= 0) {
        switch (sc) {
        case 0x00: if (len == 14 && f[13] == 0xF7) do_ping(); else goto chain; break;
        case 0x01: if (len == 26 && f[25] == 0xF7) do_peek(f); else goto chain; break;
#ifndef MON_READONLY
        case 0x02: if (len >= 22 && f[len - 1] == 0xF7 && (((len - 22) & 1) == 0)) do_poke(f, len); else goto chain; break;
        case 0x03: if (len == 54 && f[53] == 0xF7) do_call(f); else goto chain; break;
#endif
        case 0x04: if (len == 22 && f[21] == 0xF7) do_dma(f); else goto chain; break;
        default: goto chain;
        }
        return;                              /* handled: return to 0x60007E1C */
    }

chain:
    /* not ours (or a malformed monitor frame): hand to the stock veneer with the
     * original register arguments, exactly as the displaced BL would have. */
    STOCK_CALL(sysex_dispatch_veneer, void,
               (unsigned int, unsigned int, unsigned int, unsigned int),
               a0, a1, a2, a3);
}
