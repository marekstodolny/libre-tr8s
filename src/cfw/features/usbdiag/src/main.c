/* usbdiag -- 100%-OWN bare-metal TR-8S standalone firmware (NO Roland code).
 *
 * Based on hello-lcd bring-up + an own minimal class-compliant USB-MIDI device
 * stack for the BMC USB controller at 0x40062000, plus a generic diagnostic
 * protocol (PING / PEEK / POKE / DMA / STATUS / LCD / REATTACH) over USB-MIDI
 * SysEx. See README.md for the wire protocol and safety gates.
 *
 * USB hardware facts used (register map from public facts / sibling BMC work):
 *   USB_BASE 0x40062000; EPn CTRL 0x40062100+ep*8; EPn STAT 0x40062104+ep*8;
 *   EPn IN FIFO 0x40062180+ep*4; EPn OUT FIFO 0x400621C0+ep*4;
 *   EPn OUT LEN 0x40062070+ep*8; CFG RAM 0x40062200+slot*4;
 *   HW slot map: EP3 -> slot2 (bulk OUT), EP4 -> slot4 (bulk IN);
 *   DMAC0 CH1 at 0x40001020 does FIFO bursts.
 * The image is standalone: no stock kernel, app, or USB code executes.
 */
#include <stdint.h>
#include "usb_midi.h"

/* ============================ SAFETY WARNING ============================
 * Default build is READ_ONLY-ish and cannot write persistent storage:
 *   - POKE accepts only SDRAM scratch (>=0x60010000) and SRAM.
 *   - MMIO POKE and CALL/EXEC are DISABLED unless the build defines
 *     USBDIAG_ENABLE_UNSAFE=1.
 *
 * Enabling USBDIAG_ENABLE_UNSAFE exposes:
 *   - POKE into MMIO 0x40000000..0x40060000, which includes the boot SPI
 *     flash / SDHI controller windows (e.g. 0x40004000 / 0x40010000).
 *   - CALL 0x03 / uploaded Thumb code execution with full privileged CPU
 *     access (can reach NOR 0x10000000, flash/SD controllers, SCB/MPU).
 * Either can erase or corrupt persistent storage, brick a unit, or hang
 * peripherals. Use only on a unit with a verified recovery path, never in
 * the normal diagnostic build.
 * ======================================================================= */
#ifndef USBDIAG_ENABLE_UNSAFE
#define USBDIAG_ENABLE_UNSAFE 0
#endif
#if USBDIAG_ENABLE_UNSAFE
#warning "usbdiag: UNSAFE build enabled (CALL + MMIO POKE can overwrite persistent storage)"
#endif


#define REG(a)   (*(volatile uint32_t *)(uint32_t)(a))
#define SEL      0x40026218u
#define SEL_BIT  0x20000000u
#define CH7      0x40022C00u
#define TX_EN    0x00000400u
#define POLL_MAX 2000000u

#ifndef BUILD_PROJECT
#define BUILD_PROJECT "libre-tr8s"
#endif
#ifndef BUILD_VERSION
#define BUILD_VERSION "usbdiag 0.6 cfw"
#endif

#include "pfc_table.h"

/* SDRAM scratch (all 4-byte aligned; DMAC can reach SDRAM, not DTCM stack). */
#define DMA_BOUNCE   0x60B80000u   /* 64 B mask-ROM DMA stage */
#define USB_DMA_BUF  0x60B90000u   /* 512 B USB FIFO bounce */
#define USB_CFG_RAM  0x60B90200u   /* mutable config descriptor copy (>=82 B) */
#define USB_CFG_OTHER 0x60B90280u  /* other-speed config descriptor copy */

/* USB controller */
#define USB_BASE     0x40062000u
#define USB_CTRL     (USB_BASE + 0x000u)
#define USB_CFG      (USB_BASE + 0x004u)
#define USB_INT_STAT (USB_BASE + 0x008u)
#define USB_EP_INT_MASK (USB_BASE + 0x00Cu)
#define USB_EP_INT_STAT (USB_BASE + 0x010u)
#define USB_EP_INT_EN   (USB_BASE + 0x014u)
#define USB_SETUP_LATCH (USB_BASE + 0x070u)
#define USB_TIMING_CFG  (USB_BASE + 0x0F0u)
#define USB_IFACE_CFG   (USB_BASE + 0x0FCu)
#define USB_EP0_CTRL    (USB_BASE + 0x100u)
#define USB_EP0_STAT    (USB_BASE + 0x104u)
#define USB_EP_MISC_MASK (USB_BASE + 0x178u)
#define USB_EP_MISC_STAT (USB_BASE + 0x17Cu)
#define USB_EP0_IN_FIFO  (USB_BASE + 0x180u)
#define USB_EP0_OUT_FIFO (USB_BASE + 0x1C0u)
#define USB_CFG_RAM_BASE (USB_BASE + 0x200u)
#define EP_CTRL(ep)  (USB_BASE + 0x100u + (uint32_t)(ep) * 8u)
#define EP_STAT(ep)  (USB_BASE + 0x104u + (uint32_t)(ep) * 8u)
#define EP_IN_FIFO(ep)  (USB_BASE + 0x180u + (uint32_t)(ep) * 4u)
#define EP_OUT_FIFO(ep) (USB_BASE + 0x1C0u + (uint32_t)(ep) * 4u)
#define EP_OUT_LEN(ep)  (USB_BASE + 0x070u + (uint32_t)(ep) * 8u)

#define INT_VBUS    (1u << 31)
#define INT_SETCFG  (1u << 30)
#define INT_RESET   (1u << 29)
#define INT_ENUM    (1u << 28)
#define INT_SETUP   (1u << 27)
#define INT_SOF     (1u << 26)
#define INT_SUSPEND (1u << 25)
#define INT_RESUME  (1u << 24)

#define EP_OUT 3u
#define EP_IN  4u
#define EP_ALLOC_MASK ((1u << EP_OUT) | (1u << EP_IN))

/* DMAC0 channel 1 */
#define DMAC_CH1 0x40001020u
#define DMAC_CFG0_BASE 0xA0800000u
#define DMAC_CFG1_WR_FIFO 0x09000000u
#define DMAC_CFG1_RD_FIFO 0x0A000000u

#define MON_VER 0x0503u
#define POKE_CAP 0x40u
#define DMA_ROM_BASE 0x01200000u
#define DMA_ROM_END  0x01204000u   /* 16 KB mask boot ROM */
#define DMA_WINDOW   64u

/* Read-only storage dump drivers (never issue erase/program opcodes). */
#define SFC0_BASE    0x40004000u   /* boot SPI flash byte engine (SFC0) */
#define SFC0_CS      0x38u
#define SFC0_MODE    0x4cu
#define NOR_ADDR_REG 0x411000E0u   /* external NOR indirect read port (x16) */
#define NOR_DATA_REG 0x411000E8u
#define NOR_SIZE     0x04000000u   /* 64 MiB external NOR sample flash */
#define SPIFLASH_SIZE 0x01000000u  /* 24-bit boot SPI flash address space */
#define SUBCPU_FLASH_BASE 0x08000000u
#define SUBCPU_SIZE  0x00100000u   /* allow up to 1 MiB in the read command */
#define CH4_BASE     0x40022000u   /* serial channel 4: panel sub-CPU UART */
#define DUMP_CAP     0x80u
#define PANEL_CAP    0x80u         /* RAM ring buffer for passive panel RX capture */
#define SF_READ_OP   0x0bu         /* SPI fast read (read-only) */
#define CORE1_BASE   0x01100000u   /* CORE1 ITCM (own parked read service) */
#define CORE1_STACK  0x2009D0F8u   /* stock CORE1 stack top (shared SRAM) */
#define CORE1_BLK    0x20080000u   /* shared SRAM control/data block for CORE1 */
#define CORE1_DATA   (CORE1_BLK + 16u)

/* Protocol/state counters (main-loop only; no IRQs are enabled).
 * Kept in one non-zero-initialized object so it lands in .data (the flat
 * standalone linker has no allocated/zeroed .bss section). */
typedef struct {
    uint32_t last_dma_addr;
    uint16_t last_dma_len;
    uint16_t rx_frames;
    uint16_t tx_frames;
    uint16_t reattach_count;
    uint8_t  configured;
    uint8_t  high_speed;
    uint8_t  last_dma_status;
    uint8_t  reattach_req;
    uint8_t  endpoints_ready;
    uint8_t  subcpu_ready;
    uint8_t  core1_ready;
    uint8_t  panel_link_up;
    uint8_t  panel_capturing;
    uint8_t  panel_overflow;
    uint16_t panel_count;
} diag_state_t;

static diag_state_t g = { .high_speed = 1u };

/* Initialized so the flat linker keeps it in .data (there is no .bss). */
static uint8_t g_panel_buf[PANEL_CAP] = { 1u };

static void dsb(void)   { __asm__ volatile("dsb sy" ::: "memory"); }
static void irq_off(void) { __asm__ volatile("cpsid i" ::: "memory"); }

/* Tight leaf delay loop (calibrated ~5.45M iter/s from on-device tests). */
extern void delay_loop(uint32_t n);
__asm__(
    ".syntax unified\n"
    ".thumb\n"
    ".text\n"
    ".p2align 1\n"
    ".thumb_func\n"
    ".global delay_loop\n"
    "delay_loop:\n"
    "    subs r0, r0, #1\n"
    "    bne.n delay_loop\n"
    "    bx   lr\n"
);

static void send_byte(uint8_t b)
{
    uint32_t g = POLL_MAX;
    while ((uint8_t)REG(CH7 + 0x18) > 0x3C && g--) { }
    REG(CH7 + 0x08) = b;
    g = POLL_MAX; while (!(REG(CH7 + 0x04) & 0x100) && g--) { }
    g = POLL_MAX; while (!(REG(CH7 + 0x04) & 0x200) && g--) { }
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

static void lcd_init(uint8_t contrast)
{
    lcd_cmd(0x38); lcd_cmd(0x39); lcd_cmd(0x14);
    lcd_cmd(0x70 | (contrast & 0x0F));
    lcd_cmd(0x5C | ((contrast >> 4) & 0x03));
    lcd_cmd(0x6B);
    delay_loop(400000u);
    lcd_cmd(0x38); lcd_cmd(0x06); lcd_cmd(0x0C); lcd_cmd(0x38);
    delay_loop(100000u);
}

static void rail_init(void)
{
    REG(0x400266C8u) = 0x800u; REG(0x40026248u) &= ~0x00004000u;
    REG(0x400266CCu) = 0x800u; REG(0x40026248u) &= ~0x00008000u;
    REG(0x400266C4u) = 0x800u; REG(0x40026248u) &= ~0x00002000u;
    REG(0x4002668Cu) = 0x800u; REG(0x40026228u) &= ~0x00000800u;
    REG(0x40026680u) = 0x800u; REG(0x40026228u) &= ~0x00000100u;
    REG(0x400267E8u) = 0x800u; REG(0x40026260u) &= ~0x00000400u;
    REG(0x400267ECu) = 0x800u; REG(0x40026260u) &= ~0x00000800u;
    REG(0x40026218u) |= (1u << 20);
    REG(0x40026550u) = 0x800u;
    dsb();
}

static void draw_centered(uint8_t row_addr, const char *s)
{
    uint32_t len = 0;
    while (len < 16u && s[len]) ++len;
    uint32_t pad = 16u - len;
    uint32_t left = pad / 2u, right = pad - left;
    lcd_cmd(row_addr);
    for (uint32_t i = 0; i < left; ++i) lcd_data(' ');
    for (uint32_t i = 0; i < len; ++i) lcd_data((uint8_t)s[i]);
    for (uint32_t i = 0; i < right; ++i) lcd_data(' ');
}

static void draw_status(const char *line)
{
    draw_centered(0x80, BUILD_PROJECT);
    draw_centered(0xC0, line);
}

/* Physical power switch: GPIO 0x4002620C bit9 = 1 when switched OFF.
 * PFC replay already configured this pin as GPIO input; switch to OFF and cut
 * power exactly like stock firmware (mute path -> 0x40026208 bits 12/13 low). */
static int power_switch_off(void)
{
    return (REG(0x4002620Cu) & (1u << 9)) != 0u;
}

static void __attribute__((noreturn)) power_off_now(void)
{
    draw_status("Bye.");
    delay_loop(2700000u);                  /* ~500 ms so the bye is visible */
    REG(USB_CFG) |= 0x20u;                 /* detach D+ (also set PHY bit like sibling) */
    REG(USB_CTRL) |= 8u;
    dsb();
    /* Direct RMW (validated live by POKE 0x40026208=0x1C0): avoid bit-band
     * alias stores in the power-off path on this Cortex-M7. */
    REG(0x40026228u) &= ~(1u << 2);        /* stock shutdown step (audio/path) */
    REG(0x40026668u) = 0x800u;
    delay_loop(55000u);                    /* ~10 ms settle */
    REG(0x40026208u) &= ~((1u << 12) | (1u << 13)); /* stock shutdown step */
    REG(0x400264a0u) = 0x800u;
    REG(0x400264a4u) = 0x800u;
    dsb();
    for (;;) { __asm__ volatile("wfi"); }
}

/* Extra board pin-mux/audio-clock setup the stock app_entry performs via
 * 0x600504ac (0x60050738/50338/5013e/50326/507ac).  Our minimal panel replay
 * stops before these selector pages, which leaves the external memory/NOR
 * bus pins unrouted (reads return 0xFF).  These are clock/pin-mux writes only;
 * no storage controller is touched. */
static void board_pinmux_aux(void)
{
    uint32_t v;
    v = REG(0x40026004u); v = (v & ~1u) | 0x10u; REG(0x40026004u) = v;
    v = REG(0x40026008u); v = (v & ~0x7f0000u) + 0x240000u; REG(0x40026008u) = v;
    REG(0x40026008u) &= ~0x10u;
    REG(0x40026008u) |= 1u;

    REG(0x40054028u) |= 4u;                    /* audio/clock domain enable */
    v = REG(0x40055054u); REG(0x40055054u) = (v & ~0x7fu) + 18u;
    v = REG(0x40055058u); REG(0x40055058u) = (v & ~0xFFFFu) | 0x5460u;
    v = REG(0x4005505Cu); REG(0x4005505Cu) = (v & ~0xFFFFu) | 0xC350u;
    REG(0x40055060u) &= ~1u;
    REG(0x40055064u) &= ~1u;
    REG(0x40055050u) |= 1u;

    if ((REG(0x40054000u) & (1u << 24)) != 0u) {
        REG(0x40054000u) = (REG(0x40054000u) & 0xFEFFF0C0u) | 0x21Eu;
        uint32_t g = 100000u;
        while (REG(0x40054004u) == 0u && --g) { }
    }
    REG(0x40026010u) = 1u;

    /* 0x60050338 selector page writes */
    REG(0x40026640u) = 0x801u; REG(0x40026648u) = 0x801u;
    REG(0x4002664Cu) = 0x801u; REG(0x40026650u) = 0x801u;
    REG(0x40026654u) = 0x801u;
    for (uint32_t a = 0x40026600u; a <= 0x40026638u; a += 4u) REG(a) = 0x801u;
    for (uint32_t a = 0x400265B0u; a <= 0x400265ECu; a += 4u) REG(a) = 0xC01u;

    /* 0x6005013e selector page writes */
    REG(0x400267C4u) = 0x801u;
    REG(0x400267D0u) = 0x802u; REG(0x400267D4u) = 0x802u; REG(0x400267D8u) = 0x802u;
    REG(0x400267E0u) = 0x801u; REG(0x400267E4u) = 0x801u;
    for (uint32_t a = 0x40026704u; a <= 0x40026758u; a += 4u) REG(a) = 0x801u;
    for (uint32_t a = 0x40026780u; a <= 0x400267BCu; a += 4u) REG(a) = 0xC01u;

    REG(0x40026000u) |= 0x130u;
    delay_loop(5000u);
    REG(0x40054028u) |= 0x40u;

    /* 0x600507ac selector page writes */
    for (uint32_t a = 0x40026690u; a <= 0x400266A0u; a += 4u) REG(a) = 0xC02u;
    REG(0x40026674u) = 0x802u;
    REG(0x400266ACu) = 0x802u;
    REG(0x400266A8u) = 0u;
    REG(0x400266A4u) = 0u;
    REG(0x40026864u) = 0u;
    REG(0x40026868u) = 0u;
    dsb();
}

static void power_switch_task(void)
{
    if (!power_switch_off()) return;
    for (uint32_t i = 0; i < 50u; ++i) {
        delay_loop(55000u);                /* ~10 ms sample; ~500 ms debounce */
        if (!power_switch_off()) return;
    }
    power_off_now();
}

/* ---- DMAC0 CH1 FIFO helpers (register sequence proven on BMC) ------------ */
static void usb_dma_write_fifo(uint32_t fifo, const volatile uint8_t *buf, uint32_t len)
{
    if (len > 512u) len = 512u;
    volatile uint8_t *tmp = (volatile uint8_t *)USB_DMA_BUF;
    for (uint32_t i = 0; i < len; ++i) tmp[i] = buf[i];

    uint32_t words = len >> 2;
    uint32_t rem = len & 3u;
    REG(DMAC_CH1 + 0x0Cu) = fifo;
    REG(DMAC_CH1 + 0x08u) = USB_DMA_BUF;
    dsb();
    if (words) {
        REG(DMAC_CH1 + 0x04u) = DMAC_CFG1_WR_FIFO;
        REG(DMAC_CH1 + 0x00u) = DMAC_CFG0_BASE | ((words - 1u) & 0xFFFFu);
        for (volatile uint32_t t = 0; t < 500000u; ++t) {
            if ((REG(DMAC_CH1 + 0x00u) & (1u << 29)) == 0) break;
        }
    }
    if (rem) {
        REG(DMAC_CH1 + 0x04u) = DMAC_CFG1_WR_FIFO & ~0x0D000000u;
        REG(DMAC_CH1 + 0x00u) = DMAC_CFG0_BASE | ((rem - 1u) & 0xFFFFu);
        for (volatile uint32_t t = 0; t < 500000u; ++t) {
            if ((REG(DMAC_CH1 + 0x00u) & (1u << 29)) == 0) break;
        }
    }
    REG(DMAC_CH1 + 0x04u) &= ~0x00070000u;
    dsb();
}

static void usb_dma_read_fifo(uint32_t fifo, volatile uint8_t *dst, uint32_t len)
{
    if (len > 512u) len = 512u;
    volatile uint8_t *tmp = (volatile uint8_t *)USB_DMA_BUF;
    uint32_t words = len >> 2;
    uint32_t rem = len & 3u;
    REG(DMAC_CH1 + 0x0Cu) = USB_DMA_BUF;
    REG(DMAC_CH1 + 0x08u) = fifo;
    dsb();
    if (words) {
        REG(DMAC_CH1 + 0x04u) = DMAC_CFG1_RD_FIFO;
        REG(DMAC_CH1 + 0x00u) = DMAC_CFG0_BASE | ((words - 1u) & 0xFFFFu);
        for (volatile uint32_t t = 0; t < 500000u; ++t) {
            if ((REG(DMAC_CH1 + 0x00u) & (1u << 29)) == 0) break;
        }
    }
    if (rem) {
        REG(USB_CTRL) &= ~3u;
        REG(DMAC_CH1 + 0x04u) = DMAC_CFG1_RD_FIFO & ~0x0C000000u;
        REG(DMAC_CH1 + 0x00u) = DMAC_CFG0_BASE | ((rem - 1u) & 0xFFFFu);
        for (volatile uint32_t t = 0; t < 500000u; ++t) {
            if ((REG(DMAC_CH1 + 0x00u) & (1u << 29)) == 0) break;
        }
        REG(USB_CTRL) = (REG(USB_CTRL) & ~3u) | 2u;
    }
    REG(DMAC_CH1 + 0x04u) &= ~0x00070000u;
    dsb();
    for (uint32_t i = 0; i < len; ++i) dst[i] = tmp[i];
}

/* Mask-ROM DMA stage (same proven sequence the monitor build uses). */
static int rom_dma_read(uint32_t src, uint32_t dst)
{
    REG(0x40001000u) |= 0x80000000u;
    REG(0x40001028u) = src;
    REG(0x4000102Cu) = dst;
    REG(0x40001024u) = 0x18000000u;
    REG(0x40001020u) = 0xA0FF0000u;
    dsb();
    for (uint32_t t = 0x00200000u; t; --t)
        if (((REG(0x40001024u) >> 16) & 7u) == 5u) return 1;
    return 0;
}

/* ---- USB device controller ------------------------------------------------ */
static int wait_bits(volatile uint32_t *reg, uint32_t mask, int want_set)
{
    for (uint32_t t = 0; t < 2000000u; ++t) {
        uint32_t v = *reg;
        if (want_set ? ((v & mask) != 0) : ((v & mask) == 0)) return 1;
    }
    return 0;
}

static void usb_program_ep_table(int high_speed)
{
    uint16_t mps = high_speed ? 512u : 64u;
    uint8_t *cfg = (uint8_t *)USB_CFG_RAM;
    uint8_t *cfg_other = (uint8_t *)USB_CFG_OTHER;
    usb_midi_build_config(cfg, high_speed);
    usb_midi_build_config(cfg_other, !high_speed);
    cfg_other[1] = 0x07;                    /* OTHER_SPEED_CONFIGURATION */

    REG(USB_CTRL) |= 0x00010000u;
    for (uint32_t i = 0; i < 32u; ++i) REG(USB_CFG_RAM_BASE + i * 4u) = 0;
    REG(USB_CFG_RAM_BASE + 0x00u) = 0x01200120u;
    REG(USB_CFG_RAM_BASE + 0x04u) = 64u << 19;             /* EP0, 64 B */
    /* HW slot map: EP3 -> slot2 (OUT), EP4 -> slot4 (IN), both bulk (type 2). */
    REG(USB_CFG_RAM_BASE + 2u * 4u) =
        (EP_OUT) | (0u << 4) | (2u << 5) | (1u << 7) | ((uint32_t)mps << 19);
    REG(USB_CFG_RAM_BASE + 4u * 4u) =
        (EP_IN) | (1u << 4) | (2u << 5) | (1u << 7) | ((uint32_t)mps << 19);
    REG(USB_IFACE_CFG) = (1u << 24) | (1u << 2);
    REG(USB_CFG) |= 0x18u;
    REG(USB_CTRL) &= ~0x00010000u;
    dsb();
}

static void usb_reset_allocated_eps(void)
{
    REG(USB_EP_INT_MASK) |= 1u;
    REG(USB_EP0_CTRL) &= ~0x20000u;
    const uint32_t eps[2] = { EP_OUT, EP_IN };
    for (uint32_t i = 0; i < 2u; ++i) {
        uint32_t ep = eps[i];
        REG(EP_CTRL(ep)) |= 0x8000u;
        wait_bits((volatile uint32_t *)EP_CTRL(ep), 0x8000u, 0);
        uint32_t ctrl = REG(EP_CTRL(ep));
        REG(EP_CTRL(ep)) = (ctrl & 0xFF00F00Fu) | 0x00FF0000u;
    }
    REG(USB_EP_MISC_MASK) |= 0x7Fu;
    REG(USB_EP_MISC_STAT) &= ~0x7Fu;
    REG(USB_EP_INT_EN) &= ~EP_ALLOC_MASK;
    REG(USB_EP_INT_MASK) = 0xFFFFFFFFu;
    dsb();
}

static int usb_init(void)
{
    /* BMC USB clock gate + VBUS pinmux + PHY/aux block setup. */
    REG(0x40054028u) |= 8u;
    REG(0x40026808u) = 5u;
    REG(0x40050004u) &= ~4u;
    REG(0x40050014u) &= ~4u;
    REG(0x40050018u) &= ~4u;
    REG(0x40050010u) |= 4u;
    REG(0x40050000u) &= ~4u;

    REG(USB_CTRL) |= 8u;
    dsb();
    delay_loop(30000u);                     /* ~5 ms */

    REG(USB_CFG) |= 0x00800000u;
    REG(USB_CFG) = (REG(USB_CFG) | 0x84000000u) & 0x84FFBFFFu;
    REG(USB_CTRL) = (REG(USB_CTRL) & ~3u) | 2u;
    REG(USB_INT_STAT) = 0;
    dsb();
    delay_loop(18000u);                     /* ~3 ms */

    for (uint32_t t = 0; t < 100000u; ++t) {
        if ((REG(USB_INT_STAT) & 0x8000u) == 0) break;
    }
    usb_program_ep_table(1);
    usb_reset_allocated_eps();
    g.endpoints_ready = 1u;
    REG(USB_TIMING_CFG) = 0x01005F30u;
    REG(USB_CFG) &= ~0x20u;                 /* attach D+ pull-up */
    dsb();
    return 0;
}

static void usb_ep0_stall(void)
{
    REG(USB_EP0_CTRL) |= 4u;
    dsb();
}

static int usb_ep0_send(const volatile uint8_t *data, uint32_t len)
{
    uint32_t off = 0;
    uint32_t chunks = 0;
    do {
        uint32_t chunk = (len - off) > 64u ? 64u : (len - off);
        if (!wait_bits((volatile uint32_t *)USB_EP0_STAT, 0x08u, 1)) return -1;
        if (chunk) usb_dma_write_fifo(USB_EP0_IN_FIFO, data + off, chunk);
        if (!wait_bits((volatile uint32_t *)USB_EP0_STAT, 0x08u, 1)) return -1;
        REG(USB_EP0_STAT) = 0x00E70008u;
        off += chunk;
        chunks++;
    } while (off < len);
    (void)chunks;
    if (len > 0) {
        if (!wait_bits((volatile uint32_t *)USB_EP0_STAT, 0x10u, 1)) return -1;
        REG(USB_EP0_STAT) = 0x00E70010u;
    }
    return 0;
}

static void usb_send_frame(const uint8_t *frame, uint32_t len, int high_speed)
{
    uint8_t pkts[512];
    uint16_t out = usb_midi_packetize(frame, (uint16_t)len, pkts);
    uint32_t mps = high_speed ? 512u : 64u;
    uint32_t off = 0;
    while (off < out) {
        uint32_t chunk = (out - off) > mps ? mps : (out - off);
        if ((REG(EP_STAT(EP_IN)) & 0x04u) == 0) {
            REG(EP_STAT(EP_IN)) = 0x00FA6000u;
            if ((REG(EP_STAT(EP_IN)) & 0x04u) == 0)
                wait_bits((volatile uint32_t *)EP_STAT(EP_IN), 0x04u, 1);
        }
        if (chunk) usb_dma_write_fifo(EP_IN_FIFO(EP_IN), pkts + off, chunk);
        wait_bits((volatile uint32_t *)EP_STAT(EP_IN), 0x04u, 1);
        REG(EP_STAT(EP_IN)) = 0x00FA6004u;
        dsb();
        off += chunk;
    }
    g.tx_frames++;
}

static void send_nak(int hs)
{
    static const uint8_t nak[4] = { 0xF0, 0x7D, 0x7E, 0xF7 };
    usb_send_frame(nak, 4, hs);
}

static int decode_be(const uint8_t *p, int nbytes, uint32_t *out)
{
    uint32_t v = 0;
    for (int i = 0; i < nbytes * 2; ++i) {
        uint8_t n = p[i];
        if (n >= 0x10u) return -1;
        v = (v << 4) | n;
    }
    *out = v;
    return 0;
}

static uint32_t peek_region_end(uint32_t a)
{
    if (a >= 0x60000000u && a < 0x61000000u) return 0x61000000u;
    if (a >= 0x40000000u && a < 0x40060000u) return 0x40060000u;
    if (a >= 0x01000000u && a < 0x01050000u) return 0x01050000u;
    if (a >= 0x20000000u && a < 0x200C0000u) return 0x200C0000u;
    if (a >= 0x01100000u && a < 0x01180000u) return 0x01180000u;
    if (a >= 0x41000000u && a < 0x42000000u) return 0x42000000u;
    return 0;
}

static uint32_t poke_region_end(uint32_t a)
{
    /* Default: RAM only (SDRAM above our image or SRAM). MMIO writes are a
     * persistent-storage hazard and require an explicit UNSAFE build. */
    if (a >= 0x60010000u && a < 0x61000000u) return 0x61000000u;
#if USBDIAG_ENABLE_UNSAFE
    if (a >= 0x40000000u && a < 0x40060000u) return 0x40060000u; /* DANGER: MMIO */
#endif
    if (a >= 0x20000000u && a < 0x200C0000u) return 0x200C0000u;
    return 0;
}

static int put_nibble(uint8_t *dst, uint8_t b)
{
    dst[0] = (uint8_t)(b >> 4);
    dst[1] = (uint8_t)(b & 0x0Fu);
    return 2;
}

static void note_dma(uint32_t src, uint16_t len, uint8_t status)
{
    g.last_dma_addr = src;
    g.last_dma_len = len;
    g.last_dma_status = status;
}

static int dma_src_ok(uint32_t src)
{
    /* DMAC1 does a fixed 64-byte burst; stay inside the 16 KB mask ROM. */
    if (src < DMA_ROM_BASE || src > DMA_ROM_END - DMA_WINDOW) return 0;
    return (src & 3u) == 0u;
}

static void do_ping(int hs)
{
    static const uint8_t r[7] = {
        0xF0, 0x7D,
        (uint8_t)((MON_VER >> 12) & 0xF), (uint8_t)((MON_VER >> 8) & 0xF),
        (uint8_t)((MON_VER >> 4) & 0xF),  (uint8_t)(MON_VER & 0xF),
        0xF7
    };
    usb_send_frame(r, sizeof r, hs);
}

static void do_peek(const uint8_t *p, int hs)
{
    uint32_t addr, len;
    if (decode_be(p, 4, &addr) || decode_be(p + 8, 2, &len)) { send_nak(hs); return; }
    if (len > 0x80u) { send_nak(hs); return; }
    uint32_t end = peek_region_end(addr);
    if (!end || addr + len < addr || addr + len > end) { send_nak(hs); return; }

    uint8_t r[4 + 2 * 0x80];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x01;
    const volatile uint8_t *q = (const volatile uint8_t *)(uint32_t)addr;
    for (uint32_t i = 0; i < len; ++i)
        o += put_nibble(r + o, q[i]);
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}

static void do_poke(const uint8_t *p, uint16_t plen, int hs)
{
    if (plen < 10u || ((plen - 8u) & 1u) != 0u) { send_nak(hs); return; }
    uint32_t addr;
    if (decode_be(p, 4, &addr)) { send_nak(hs); return; }
    uint32_t n = (uint32_t)(plen - 8u) >> 1;
    if (n > POKE_CAP) { send_nak(hs); return; }
    uint32_t end = poke_region_end(addr);
    if (!end || addr + n < addr || addr + n > end) { send_nak(hs); return; }
    for (uint32_t i = 0; i < n * 2u; ++i)
        if (p[8u + i] >= 0x10u) { send_nak(hs); return; }
    volatile uint8_t *dst = (volatile uint8_t *)(uint32_t)addr;
    uint32_t i = 0;
    while (i < n) {
        if (((addr + i) & 3u) == 0u && (n - i) >= 4u) {
            uint32_t q = 8u + 2u * i;
            uint32_t w = (uint32_t)((p[q] << 4) | p[q + 1u]);
            w |= (uint32_t)((p[q + 2u] << 4) | p[q + 3u]) << 8;
            w |= (uint32_t)((p[q + 4u] << 4) | p[q + 5u]) << 16;
            w |= (uint32_t)((p[q + 6u] << 4) | p[q + 7u]) << 24;
            *(volatile uint32_t *)(uintptr_t)(addr + i) = w;
            i += 4u;
        } else {
            dst[i] = (uint8_t)((p[8u + 2u * i] << 4) | p[8u + 2u * i + 1u]);
            i++;
        }
    }

    uint8_t r[8];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x02;
    o += put_nibble(r + o, (uint8_t)(n >> 8));
    o += put_nibble(r + o, (uint8_t)(n & 0xFFu));
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}

static void do_dma(const uint8_t *p, int hs)
{
    uint32_t src;
    if (decode_be(p, 4, &src)) { send_nak(hs); return; }
    if (!dma_src_ok(src)) { send_nak(hs); return; }
    uint8_t status = (uint8_t)rom_dma_read(src, DMA_BOUNCE);
    note_dma(src, (uint16_t)DMA_WINDOW, status);

    uint8_t r[5 + 128 + 1];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x04;
    o += put_nibble(r + o, status);
    const volatile uint8_t *q = (const volatile uint8_t *)DMA_BOUNCE;
    for (uint32_t i = 0; i < DMA_WINDOW; ++i)
        o += put_nibble(r + o, q[i]);
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}

static void do_status(int hs)
{
    uint8_t f[16];
    f[0] = (uint8_t)((MON_VER >> 8) & 0xFFu);
    f[1] = (uint8_t)(MON_VER & 0xFFu);
    f[2] = (uint8_t)((g.configured ? 1u : 0u) | (g.high_speed ? 2u : 0u));
    f[3] = g.last_dma_status;
    f[4] = (uint8_t)(g.last_dma_addr >> 24);
    f[5] = (uint8_t)(g.last_dma_addr >> 16);
    f[6] = (uint8_t)(g.last_dma_addr >> 8);
    f[7] = (uint8_t)g.last_dma_addr;
    f[8] = (uint8_t)(g.last_dma_len >> 8);
    f[9] = (uint8_t)g.last_dma_len;
    f[10] = (uint8_t)(g.rx_frames >> 8);
    f[11] = (uint8_t)g.rx_frames;
    f[12] = (uint8_t)(g.tx_frames >> 8);
    f[13] = (uint8_t)g.tx_frames;
    f[14] = (uint8_t)(g.reattach_count >> 8);
    f[15] = (uint8_t)g.reattach_count;

    uint8_t r[3 + 32 + 1];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x05;
    for (int i = 0; i < 16; ++i)
        o += put_nibble(r + o, f[i]);
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}

static void do_lcd(const uint8_t *p, uint16_t plen, int hs)
{
    if (plen < 1u || plen > 17u) { send_nak(hs); return; }
    uint8_t row = p[0];
    if (row > 1u) { send_nak(hs); return; }
    uint16_t tlen = (uint16_t)(plen - 1u);
    for (uint16_t i = 0; i < tlen; ++i) {
        uint8_t c = p[1u + i];
        if (c < 0x20u || c > 0x7Eu) { send_nak(hs); return; }
    }
    char buf[17];
    for (uint16_t i = 0; i < tlen; ++i)
        buf[i] = (char)p[1u + i];
    buf[tlen] = '\0';
    draw_centered(row ? 0xC0u : 0x80u, buf);

    uint8_t r[5];
    r[0] = 0xF0; r[1] = 0x7D; r[2] = 0x06; r[3] = row; r[4] = 0xF7;
    usb_send_frame(r, (uint32_t)sizeof r, hs);
}

static void do_reattach(int hs)
{
    static const uint8_t r[4] = { 0xF0, 0x7D, 0x07, 0xF7 };
    usb_send_frame(r, (uint32_t)sizeof r, hs);
    g.reattach_req = 1u;
}

static void do_dma2(const uint8_t *p, int hs)
{
    uint32_t src, len;
    if (decode_be(p, 4, &src) || decode_be(p + 8, 2, &len)) { send_nak(hs); return; }
    if (len < 1u || len > DMA_WINDOW) { send_nak(hs); return; }
    if (!dma_src_ok(src)) { send_nak(hs); return; }
    uint8_t status = (uint8_t)rom_dma_read(src, DMA_BOUNCE);
    note_dma(src, (uint16_t)len, status);

    uint8_t r[3 + 4 + 2 * DMA_WINDOW + 1];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x08;
    o += put_nibble(r + o, status);
    o += put_nibble(r + o, (uint8_t)len);
    const volatile uint8_t *q = (const volatile uint8_t *)DMA_BOUNCE;
    for (uint32_t i = 0; i < len; ++i)
        o += put_nibble(r + o, q[i]);
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}

#if USBDIAG_ENABLE_UNSAFE
static int call_addr_ok(uint32_t a)
{
    if (a >= 0x60010000u && a < 0x61000000u) return 1;   /* SDRAM scratch */
    if (a >= 0x20000000u && a < 0x200C0000u) return 1;   /* SRAM */
    return 0;
}

static void do_call(const uint8_t *p, int hs)
{
    uint32_t addr, a0, a1, a2, a3;
    if (decode_be(p, 4, &addr) || decode_be(p + 8, 4, &a0) ||
        decode_be(p + 16, 4, &a1) || decode_be(p + 24, 4, &a2) ||
        decode_be(p + 32, 4, &a3)) { send_nak(hs); return; }
    if (!call_addr_ok(addr)) { send_nak(hs); return; }
    uint32_t (*volatile fn)(uint32_t, uint32_t, uint32_t, uint32_t) =
        (uint32_t (*)(uint32_t, uint32_t, uint32_t, uint32_t))(uintptr_t)(addr | 1u);
    uint32_t ret = fn(a0, a1, a2, a3);
    uint8_t r[12];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x03;
    o += put_nibble(r + o, (uint8_t)(ret >> 24));
    o += put_nibble(r + o, (uint8_t)(ret >> 16));
    o += put_nibble(r + o, (uint8_t)(ret >> 8));
    o += put_nibble(r + o, (uint8_t)ret);
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}
#endif /* USBDIAG_ENABLE_UNSAFE */

static void do_lcd_raw(const uint8_t *p, uint16_t plen, int hs)
{
    if (plen < 4u || plen > 128u || (plen & 3u) != 0u) { send_nak(hs); return; }
    uint32_t pairs = (uint32_t)plen >> 2;
    for (uint32_t i = 0; i < plen; ++i)
        if (p[i] >= 0x10u) { send_nak(hs); return; }
    for (uint32_t i = 0; i < pairs; ++i) {
        uint8_t rs = (uint8_t)((p[4u * i] << 4) | p[4u * i + 1u]);
        if (rs > 1u) { send_nak(hs); return; }
    }
    for (uint32_t i = 0; i < pairs; ++i) {
        uint8_t rs = (uint8_t)((p[4u * i] << 4) | p[4u * i + 1u]);
        uint8_t b = (uint8_t)((p[4u * i + 2u] << 4) | p[4u * i + 3u]);
        if (rs == 0u) lcd_cmd(b);
        else lcd_data(b);
    }
    uint8_t r[5] = { 0xF0, 0x7D, 0x0A, (uint8_t)pairs, 0xF7 };
    usb_send_frame(r, (uint32_t)sizeof r, hs);
}

/* Own minimal CORE1 NOR read service.  The stock sound-engine core does a
 * substantial register-only BMCInit before stock CORE0 ever touches the
 * indirect NOR port; our own init below replays the register facts from that
 * sequence.  CORE1 itself is parked in a tiny loop that copies
 * [0x10000000+off .. +len) into shared SRAM at CORE1_BLK+16 (kept as a
 * cross-check; the indirect port is the real NOR path on this SoC). */
__asm__(
    ".syntax unified\n"
    ".thumb\n"
    ".text\n"
    ".p2align 1\n"
    ".global core1_reader_blob\n"
    ".thumb_func\n"
    "core1_reader_blob:\n"
    "    movw r4, #0x0000\n"
    "    movt r4, #0x2008\n"          /* r4 = 0x20080000 shared control block */
    "1:\n"
    "    ldr  r0, [r4, #0]\n"
    "    cmp  r0, #1\n"
    "    bne  1b\n"
    "    ldr  r1, [r4, #4]\n"         /* byte offset into NOR */
    "    movw r2, #0x0000\n"
    "    movt r2, #0x1000\n"          /* 0x10000000 NOR window on CORE1 bus */
    "    add  r1, r1, r2\n"
    "    ldr  r2, [r4, #8]\n"         /* length */
    "    add  r3, r4, #16\n"          /* shared data buffer */
    "2:\n"
    "    cmp  r2, #0\n"
    "    beq  3f\n"
    "    ldrb r5, [r1], #1\n"
    "    strb r5, [r3], #1\n"
    "    subs r2, r2, #1\n"
    "    b    2b\n"
    "3:\n"
    "    movs r0, #2\n"
    "    str  r0, [r4, #0]\n"
    "    b    1b\n"
    ".global core1_reader_blob_end\n"
    "core1_reader_blob_end:\n"
);
extern const uint8_t core1_reader_blob[];
extern const uint8_t core1_reader_blob_end[];

/* Register-only BMC/DSP system-block init, derived from the stock CORE1
 * BMCInit sequence.  It only configures volatile clocks/bus/DSP-block
 * registers (no storage command is issued here); NOR traffic remains
 * read-only. */
static void bmc_sys_init(void)
{
    uint32_t g;
    uint32_t d, i, base;

    /* Stock CORE0 writes the handoff value here before CORE1 starts; stock
     * CORE1 then programs the DSP/bus block and sets 6. */
    REG(0x4110003Cu) = 0u;

    /* Stock CORE1 early clock claim (0x1100b30). */
    REG(0x40026000u) |= 0x130u;
    delay_loop(5000u);
    REG(0x40026000u) |= 1u;
    REG(0x4110000Cu) = 0x80000000u;
    for (g = 2000000u; g && (REG(0x4110000Cu) & 0x80000000u); --g) { }

    /* Stock CORE1 0x1101c18: enable the second DMA/Bus page. */
    REG(0x40030000u) |= 0x80000000u;

    /* Stock CORE1 0x1116386 system-block bring-up. */
    REG(0x40026000u) |= 0x111u;
    REG(0x4110000Cu) = 0x80000000u;
    for (g = 2000000u; g && (REG(0x4110000Cu) & 0x80000000u); --g) { }
    REG(0x41100020u) = 0x31u;
    REG(0x4110003Cu) = 6u;
    delay_loop(100000u);

    /* Stock CORE1 0x11165dc: memory-controller/bus setup.  The stock enable
     * shadow starts at 0x20000000 and each OR is written in full. */
    REG(0x4110002Cu) = 0x2422220Bu;
    REG(0x411000ECu) = 0u;
    REG(0x41100004u) = 0x24000000u;   /* shadow 0x20000000 | 0x04000000 */
    REG(0x41100080u) = 0x80400004u;
    REG(0x41100084u) = 0u;
    REG(0x41100088u) = 0u;
    REG(0x4110008Cu) = 0u;
    REG(0x41100090u) = 0x80000005u;
    REG(0x41100094u) = 0u;
    REG(0x41100098u) = 0u;
    REG(0x4110009Cu) = 0u;

    /* IDM clear (stock polls bit31 of +0x54 between trigger and completion). */
    for (g = 2000000u; g && (REG(0x41100054u) & 0x80000000u); --g) { }
    REG(0x41100050u) = 0u;
    REG(0x41100054u) = 0xC0020000u;
    for (g = 2000000u; g && (REG(0x41100054u) & 0x80000000u); --g) { }

    /* EDM clear (+0x44). */
    for (g = 2000000u; g && (REG(0x41100044u) & 0x80000000u); --g) { }
    REG(0x41100040u) = 0u;
    REG(0x41100044u) = 0xC0400000u;
    for (g = 2000000u; g && (REG(0x41100044u) & 0x80000000u); --g) { }

    /* Second enable-mask step from 0x1116500. */
    REG(0x41100004u) = 0x25000000u;   /* shadow | 0x01000000 */

    /* Stock 0x1116548: per-DSP 8-word init clusters copied from the stock
     * table into the six slave blocks (+0x20..+0x3C) and the master (+0x00). */
    for (d = 0u; d < 6u; ++d) {
        base = 0x41104000u + d * 0x1000u;
        REG(base + 0x20u) = 0x84000005u;
        REG(base + 0x24u) = 0x04000000u;
        REG(base + 0x28u) = 0x04000000u;
        REG(base + 0x2Cu) = 0x04000000u;
        REG(base + 0x30u) = 0x84000005u;
        REG(base + 0x34u) = 0x04000000u;
        REG(base + 0x38u) = 0x04000000u;
        REG(base + 0x3Cu) = 0x04000000u;
    }
    REG(0x41102000u) = 0x04000005u;
    REG(0x41102004u) = 0x04000000u;
    REG(0x41102008u) = 0x04000000u;
    REG(0x4110200Cu) = 0x04000000u;
    REG(0x41102010u) = 0x04000005u;
    REG(0x41102014u) = 0x04000000u;
    REG(0x41102018u) = 0x04000000u;
    REG(0x4110201Cu) = 0x04000000u;

    /* Stock 0x1116576: +0x310 = 0x20000000 on master and slaves. */
    for (d = 0u; d < 6u; ++d)
        REG(0x41104000u + d * 0x1000u + 0x310u) = 0x20000000u;
    REG(0x41102310u) = 0x20000000u;

    /* Stock 0x1116340: PRG/IPG page maps. */
    for (d = 0u; d < 6u; ++d) {
        base = 0x41104000u + d * 0x1000u;
        for (i = 0u; i < 16u; ++i)
            REG(base + 0x100u + i * 4u) = 0x80000000u | (i << 12);
        REG(base + 0x140u) = 0x20000000u;
        for (i = 0u; i < 12u; ++i)
            REG(base + 0x200u + i * 4u) = 0x80000000u | (i << 10);
        REG(base + 0x240u) = 0x20000000u;
    }
    for (i = 0u; i < 16u; ++i)
        REG(0x41102100u + i * 4u) = 0x80000000u | (i << 12);
    REG(0x41102140u) = 0x20000000u;

    /* Stock 0x1101e30: system constants, bus-peer bases, then the bit-8 pulse
     * on 0x40026000. */
    REG(0x411000C0u) = 0x0F033333u;
    REG(0x411000C4u) = 0xFF043731u;
    for (i = 0u; i < 6u; ++i)
        REG(0x411000C8u + i * 4u) = 0xFF033333u;
    REG(0x41100070u) = 0x41000000u;
    REG(0x41100074u) = 0x40800000u;
    REG(0x40026000u) &= ~0x100u;
    delay_loop(55000u);
    REG(0x40026000u) |= 0x100u;
    delay_loop(55000u);

    /* Final DSP enable mask from CORE1_DSPEnable (0x1101f12): shadow becomes
     * 0x27007FFF. */
    REG(0x41100004u) = 0x27007FFFu;
    delay_loop(55000u);
    dsb();
}

static void core1_start(void)
{
    /* Park CORE1 safely in our own read-only service before releasing it. */
    volatile uint32_t *vt = (volatile uint32_t *)(uintptr_t)CORE1_BASE;
    for (uint32_t i = 0; i < 16u; ++i) vt[i] = (uint32_t)(CORE1_BASE + 0x40u) | 1u;
    vt[0] = CORE1_STACK;

    /* The asm label is a .thumb_func, so its C symbol has bit0 set; mask it
     * before treating the address as a byte pointer. */
    uintptr_t src_addr = (uintptr_t)core1_reader_blob & ~(uintptr_t)1u;
    uintptr_t end_addr = (uintptr_t)core1_reader_blob_end & ~(uintptr_t)1u;
    const volatile uint8_t *src = (const volatile uint8_t *)src_addr;
    uint32_t n = (uint32_t)(end_addr - src_addr);
    if (n > 0x100u) n = 0x100u;
    volatile uint8_t *dst = (volatile uint8_t *)(uintptr_t)(CORE1_BASE + 0x40u);
    for (uint32_t i = 0; i < n; ++i) dst[i] = src[i];

    volatile uint32_t *blk = (volatile uint32_t *)(uintptr_t)CORE1_BLK;
    blk[0] = 0u; blk[1] = 0u; blk[2] = 0u;
    dsb();

    /* Stock chip-common CORE1 start pulse (facts 1952/2541): +0x54=1,
     * +0x58 bit0 clear, then 0x40054028 bit0 clear-then-set. */
    REG(0x40051054u) = 1u;
    REG(0x40051058u) &= ~1u;
    REG(0x40054028u) &= ~1u;
    dsb();
    REG(0x40054028u) |= 1u;
    dsb();
    delay_loop(55000u);                /* ~10 ms settle */
    delay_loop(55000u);
    dsb();
}

static int core1_nor_read(uint32_t off, uint8_t *dst, uint32_t len)
{
    if (!g.core1_ready) {
        core1_start();
        bmc_sys_init();
        g.core1_ready = 1u;
    }
    volatile uint32_t *blk = (volatile uint32_t *)(uintptr_t)CORE1_BLK;
    blk[0] = 0u;
    blk[1] = off;
    blk[2] = len;
    dsb();
    blk[0] = 1u;
    dsb();
    uint32_t g = 500000u;
    while (blk[0] == 1u) {
        if (--g == 0u) {
            blk[0] = 0u;
            return 1u;
        }
    }
    if (blk[0] != 2u) { blk[0] = 0u; return 1u; }
    const volatile uint8_t *src = (const volatile uint8_t *)(uintptr_t)CORE1_DATA;
    for (uint32_t i = 0; i < len; ++i) dst[i] = src[i];
    dsb();
    blk[0] = 0u;
    dsb();
    return 0u;
}

/* ===================== read-only persistent-store drivers =====================
 * These routines ONLY read:
 *   - boot SPI flash: single-line 0x0B fast read via SFC0 0x40004000 (PIO; no
 *     erase/program/write-enable opcode is ever sent).
 *   - external NOR: the proven indirect x16 read port at 0x411000E0/E8 (stub_nor
 *     sequence; no CFI command/program/erase writes).
 *   - panel sub-CPU flash: STM32 serial-bootloader sync 0x7F + read-block 0x11
 *     only, over channel 4. The 0x92 readout-unprotect (mass erase), 0x43 erase
 *     and 0x31 write commands are deliberately never sent.
 * All polls are bounded; timeouts return a non-zero status, never retry a write.
 * ============================================================================ */

static int spiflash_read(uint32_t off, uint8_t *dst, uint32_t len)
{
    if (len == 0u || len > DUMP_CAP || off > SPIFLASH_SIZE - len) return 1u;
    volatile uint8_t *eb = (volatile uint8_t *)(uintptr_t)SFC0_BASE;

    /* Wait for the controller/flash to become idle (bit1 of +0x00). */
    uint32_t g = 200000u;
    while ((REG(SFC0_BASE) & 2u) != 0u) {
        if (--g == 0u) return 1u;
    }

    /* Reset TX/RX FIFOs (bits 12/11 of +0x4c), select channel 0 single-line. */
    REG(SFC0_BASE + SFC0_MODE) |= (1u << 11) | (1u << 12);
    eb[0x3a] = (uint8_t)(eb[0x3a] & ~3u);
    REG(SFC0_BASE + SFC0_MODE) &= ~0x300u;
    eb[0x3b] = 0u;
    REG(SFC0_BASE + 0x34u) |= 2u;          /* RX enable (bit1) */
    *(volatile uint16_t *)(uintptr_t)(SFC0_BASE + 0x3cu) =
        (uint16_t)(5u + len);              /* 5 header bytes + data */
    REG(SFC0_BASE + 0x28u) |= 0x40u;       /* bit6: start/enable */
    REG(SFC0_BASE + SFC0_MODE) &= ~(1u << 10);
    eb[SFC0_CS] = 1u;                      /* assert CS */

    /* 0x0B fast read + 24-bit address + 1 dummy byte. */
    eb[0x50] = SF_READ_OP;
    eb[0x50] = (uint8_t)(off >> 16);
    eb[0x50] = (uint8_t)(off >> 8);
    eb[0x50] = (uint8_t)off;
    eb[0x50] = 0u;
    REG(SFC0_BASE + SFC0_MODE) |= (1u << 10);  /* kick */
    eb[0x50] = 0u;                         /* first data clock byte */
    dsb();

    uint8_t status = 0u;
    uint32_t timeout = 200000u;

    /* Discard the 5 echoed header bytes. */
    for (uint32_t i = 0; i < 5u; ++i) {
        int got = 0;
        for (g = timeout; g; --g) {
            if (((REG(SFC0_BASE + 0x40u) >> 8) & 0xFFu) != 0u) {
                (void)eb[0x90];
                got = 1;
                break;
            }
        }
        if (!got) { status = 1u; goto done; }
    }

    uint32_t tx_written = 6u;              /* 5 header bytes + 1 kick byte */
    uint32_t tx_target = 5u + len;
    g = timeout;
    for (uint32_t i = 0; i < len; ) {
        uint32_t st = REG(SFC0_BASE + 0x40u);
        uint32_t rx_cnt = (st >> 8) & 0xFFu;
        uint32_t tx_cnt = (st >> 16) & 0xFFu;
        if (tx_written < tx_target && tx_cnt < 16u) {
            eb[0x50] = 0u;
            tx_written++;
        }
        if (rx_cnt != 0u) {
            dst[i++] = eb[0x90];
            g = timeout;
            continue;
        }
        if (--g == 0u) { status = 1u; break; }
    }

done:
    eb[SFC0_CS] = 0u;                      /* deassert CS */
    dsb();
    return status;
}

static int nor_read_port(uint32_t off, uint8_t *dst, uint32_t len)
{
    uint32_t i = 0;
    while (i < len) {
        uint32_t pos = off + i;
        uint32_t word_off = pos & ~1u;
        REG(NOR_ADDR_REG) = 0x10000000u + word_off;
        REG(NOR_DATA_REG) = 0u;
        dsb();
        uint32_t v = 0, g = 200000u;
        do { v = REG(NOR_DATA_REG); } while ((v & 0x80000000u) && --g);
        if (v & 0x80000000u) return 1u;
        uint16_t w = (uint16_t)(v & 0xFFFFu);
        if ((pos & 1u) == 0u) {
            dst[i++] = (uint8_t)(w & 0xFFu);
            if (i < len) dst[i++] = (uint8_t)(w >> 8);
        } else {
            dst[i++] = (uint8_t)(w >> 8);
        }
    }
    return 0u;
}

static int nor_read(uint32_t off, uint8_t *dst, uint32_t len)
{
    if (len == 0u || len > DUMP_CAP || off > NOR_SIZE - len) return 1u;
    int rc = core1_nor_read(off, dst, len);
    int all_ff = 1;
    if (rc == 0u) {
        for (uint32_t i = 0; i < len; ++i)
            if (dst[i] != 0xFFu) { all_ff = 0; break; }
    }
    if (rc == 0u && !all_ff) return 0u;
    /* Fallback / cross-check: the stock indirect host-port triple. */
    uint8_t tmp[DUMP_CAP];
    if (nor_read_port(off, tmp, len) == 0u) {
        int tmp_ff = 1;
        for (uint32_t i = 0; i < len; ++i)
            if (tmp[i] != 0xFFu) { tmp_ff = 0; break; }
        if (!tmp_ff) {
            for (uint32_t i = 0; i < len; ++i) dst[i] = tmp[i];
            return 0u;
        }
    }
    return (rc == 0u) ? 0u : 1u;
}

static int ch4_wait_tx_room(void)
{
    for (uint32_t g = 500000u; g; --g) {
        if (((REG(CH4_BASE + 0x18u)) & 0xFFu) <= 0x3Cu) return 1;
    }
    return 0;
}

static int ch4_putc(uint8_t b)
{
    if (!ch4_wait_tx_room()) return 0;
    REG(CH4_BASE + 0x08u) = b;
    return 1;
}

static int ch4_getc(uint8_t *out, uint32_t spins)
{
    while (spins--) {
        if ((((REG(CH4_BASE + 0x18u)) >> 8) & 0xFFu) != 0u) {
            *out = (uint8_t)(REG(CH4_BASE + 0x08u) & 0xFFu);
            return 1;
        }
    }
    return 0;
}

static int subcpu_ack(void)
{
    uint8_t b;
    if (!ch4_getc(&b, 2000000u)) return 0;
    return b == 0x79u;
}

/* Channel-4 runtime panel-link setup.  This is the stock serial_channel_init(4,
 * desc) configuration shared by the updater and the live panel link (descriptor
 * {b301,0010,0803,030c,2000}), plus the pinmux writes.  It deliberately does NOT
 * touch the 0x40026218 reset/select lines and does NOT transmit anything. */
static void ch4_link_init(uint32_t mode04)
{
    REG(0x40026558u) = 0u;
    REG(0x40026a30u) = 6u;
    REG(0x4002655cu) = 0x806u;

    REG(CH4_BASE + 0x00u) = 0xFFFF8000u;
    REG(CH4_BASE + 0x14u) = 0x0000000Cu;
    REG(CH4_BASE + 0x14u) = 0x00000803u;
    REG(CH4_BASE + 0x18u) = 0x00002000u;
    REG(CH4_BASE + 0x04u) = mode04;
    REG(CH4_BASE + 0x0Cu) = 0x0000030Cu;
    REG(CH4_BASE + 0x00u) = 0x0000B301u;
    dsb();
    delay_loop(55000u);
}

/* Stock runtime panel link uses descriptor 0x600b855c (+0x04 = 0). */
static void panel_link_init(void)
{
    ch4_link_init(0x00000000u);
}

/* Channel-4 status/RX interrupt acknowledgement, matching the stock IRQ
 * handler's channel-register sequence (the registered ISR callback itself is
 * not used here; we poll the same FIFO and status bits).  MMIO-only. */
static void panel_ack_status(void)
{
    uint32_t st = REG(CH4_BASE + 0x04u);
    if (st & 0x3800u) {
        REG(CH4_BASE + 0x04u) = st | 0x8000u;
        REG(CH4_BASE + 0x14u) |= 8u;
        REG(CH4_BASE + 0x14u) |= 2u;
    }
}

static void panel_drain_hw(void)
{
    panel_ack_status();
    uint32_t guard = 128u;
    while (guard-- && (((REG(CH4_BASE + 0x18u) >> 8) & 0xFFu) != 0u))
        (void)REG(CH4_BASE + 0x08u);
}

/* Passive capture: drain RX bytes into the RAM ring while started. */
static void panel_poll(void)
{
    if (!g.panel_capturing) return;
    panel_ack_status();
    for (uint32_t i = 0; i < 64u; ++i) {
        if ((((REG(CH4_BASE + 0x18u) >> 8) & 0xFFu) == 0u)) break;
        uint8_t b = (uint8_t)(REG(CH4_BASE + 0x08u) & 0xFFu);
        if (g.panel_count < PANEL_CAP) g_panel_buf[g.panel_count++] = b;
        else g.panel_overflow = 1u;
    }
}

static int subcpu_init(void)
{
    /* Stop a passive capture if one was running; the bootloader path is going
     * to reset the panel controller and reuse channel 4 for sync/read. */
    g.panel_capturing = 0u;
    g.panel_link_up = 0u;
    g.panel_count = 0u;
    g.panel_overflow = 0u;

    /* Stock reset/select pulse on GPIO 0x40026218 bits 25/24 (bit-band writes
     * 25=0, 24=1, 25=1 with 1 ms / 1 ms / 500 ms delays).  No storage write. */
    REG(0x40026218u) &= ~(1u << 25);
    delay_loop(5500u);
    REG(0x40026218u) |= (1u << 24);
    delay_loop(5500u);
    REG(0x40026218u) |= (1u << 25);
    delay_loop(2700000u);

    /* Stock updater uses descriptor 0x6008ba9c (+0x04 = 0x0010). */
    ch4_link_init(0x00000010u);

    /* Drain any stale bytes, then STM32 bootloader sync 0x7F -> ACK 0x79. */
    for (uint32_t i = 0; i < 64u; ++i) {
        uint8_t b;
        if (!ch4_getc(&b, 1000u)) break;
    }
    for (int attempt = 0; attempt < 3; ++attempt) {
        if (!ch4_putc(0x7Fu)) return 0;
        if (subcpu_ack()) return 1;
        delay_loop(55000u);
    }
    return 0;
}

static int subcpu_read(uint32_t off, uint8_t *dst, uint32_t len)
{
    if (len == 0u || len > DUMP_CAP || off > SUBCPU_SIZE - len) return 1u;
    if (!g.subcpu_ready) {
        if (!subcpu_init()) return 2u;
        g.subcpu_ready = 1u;
    }
    /* Read Memory command 0x11 / 0xEE only. */
    if (!ch4_putc(0x11u) || !ch4_putc(0xEEu) || !subcpu_ack()) goto fail;

    uint32_t addr = SUBCPU_FLASH_BASE + off;
    uint8_t a[4] = {
        (uint8_t)(addr >> 24), (uint8_t)(addr >> 16),
        (uint8_t)(addr >> 8), (uint8_t)addr
    };
    for (uint32_t i = 0; i < 4u; ++i)
        if (!ch4_putc(a[i])) goto fail;
    if (!ch4_putc((uint8_t)(a[0] ^ a[1] ^ a[2] ^ a[3])) || !subcpu_ack()) goto fail;

    uint8_t lm1 = (uint8_t)(len - 1u);
    if (!ch4_putc(lm1) || !ch4_putc((uint8_t)~lm1) || !subcpu_ack()) goto fail;

    for (uint32_t i = 0; i < len; ++i)
        if (!ch4_getc(&dst[i], 2000000u)) goto fail;
    return 0u;
fail:
    g.subcpu_ready = 0u;
    return 1u;
}

static void panel_reply(uint8_t status, uint16_t count, const uint8_t *data, int hs)
{
    uint8_t r[3 + 6 + 2 * PANEL_CAP + 1];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x0F;
    o += put_nibble(r + o, status);
    o += put_nibble(r + o, (uint8_t)(count >> 8));
    o += put_nibble(r + o, (uint8_t)count);
    for (uint32_t i = 0; i < count; ++i)
        o += put_nibble(r + o, data[i]);
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}

/* 0x0F PANEL/INPUT: scoped passive listener for serial channel 4 RX.
 * Subcommands: 0 start, 1 stop, 2 drain (read+clear), 3 clear, 4 status (read,
 * no clear).  Reply: nib(status) nib(count:2) nib(data).  Status bits:
 * 0 = capturing, 1 = overflow, 2 = link initialized. */
static void do_panel(const uint8_t *p, uint16_t plen, int hs)
{
    if (plen != 1u) { send_nak(hs); return; }
    uint8_t sub = p[0];
    uint16_t n = 0u;
    const uint8_t *data = g_panel_buf;
    uint8_t clear_after = 0u;

    switch (sub) {
    case 0x00:  /* start */
        if (!g.panel_link_up) {
            panel_link_init();
            g.panel_link_up = 1u;
        }
        panel_drain_hw();
        g.panel_count = 0u;
        g.panel_overflow = 0u;
        g.panel_capturing = 1u;
        break;
    case 0x01:  /* stop */
        g.panel_capturing = 0u;
        break;
    case 0x02:  /* drain (clear after reply copy) */
        n = g.panel_count;
        if (n > PANEL_CAP) n = PANEL_CAP;
        clear_after = 1u;
        break;
    case 0x03:  /* clear */
        g.panel_count = 0u;
        g.panel_overflow = 0u;
        break;
    case 0x04:  /* status (peek, do not clear) */
        n = g.panel_count;
        if (n > PANEL_CAP) n = PANEL_CAP;
        break;
    default:
        send_nak(hs);
        return;
    }

    uint8_t status = (uint8_t)((g.panel_capturing ? 1u : 0u) |
                               (g.panel_overflow ? 2u : 0u) |
                               (g.panel_link_up ? 4u : 0u));
    panel_reply(status, n, data, hs);
    if (clear_after) {
        g.panel_count = 0u;
        g.panel_overflow = 0u;
    }
}

static void do_dump_read(uint8_t cmd, const uint8_t *p, int hs,
                         int which)
{
    uint32_t off, len;
    if (decode_be(p, 4, &off) || decode_be(p + 8, 2, &len)) { send_nak(hs); return; }
    if (len < 1u || len > DUMP_CAP) { send_nak(hs); return; }
    uint32_t limit = (which == 0) ? SPIFLASH_SIZE :
                     (which == 1) ? NOR_SIZE : SUBCPU_SIZE;
    if (off > limit - len) { send_nak(hs); return; }

    uint8_t data[DUMP_CAP];
    for (uint32_t i = 0; i < len; ++i) data[i] = 0xFFu;
    uint8_t status;
    if (which == 0) status = (uint8_t)spiflash_read(off, data, len);
    else if (which == 1) status = (uint8_t)nor_read(off, data, len);
    else status = (uint8_t)subcpu_read(off, data, len);

    uint8_t r[3 + 2 + 2 * DUMP_CAP + 1];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = cmd;
    o += put_nibble(r + o, status);
    for (uint32_t i = 0; i < len; ++i)
        o += put_nibble(r + o, data[i]);
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}

static void do_cpuinfo(int hs)
{
    uint32_t f[16];
    f[0]  = REG(0xE000ED00u);   /* CPUID */
    f[1]  = REG(0xE000ED04u);   /* ICSR */
    f[2]  = REG(0xE000ED08u);   /* VTOR */
    f[3]  = REG(0xE000ED0Cu);   /* AIRCR */
    f[4]  = REG(0xE000ED10u);   /* SCR */
    f[5]  = REG(0xE000ED14u);   /* CCR */
    f[6]  = REG(0xE000ED24u);   /* SHCSR */
    f[7]  = REG(0xE000ED28u);   /* CFSR */
    f[8]  = REG(0xE000ED2Cu);   /* HFSR */
    f[9]  = REG(0xE000ED30u);   /* DFSR */
    f[10] = REG(0xE000ED34u);   /* MMFAR */
    f[11] = REG(0xE000ED38u);   /* BFAR */
    uint32_t msp, psp, control, primask, faultmask, basepri;
    __asm__ volatile("mrs %0, msp" : "=r"(msp));
    __asm__ volatile("mrs %0, psp" : "=r"(psp));
    __asm__ volatile("mrs %0, control" : "=r"(control));
    __asm__ volatile("mrs %0, primask" : "=r"(primask));
    __asm__ volatile("mrs %0, faultmask" : "=r"(faultmask));
    __asm__ volatile("mrs %0, basepri" : "=r"(basepri));
    f[12] = msp;
    f[13] = psp;
    f[14] = (control & 0xFFu) | ((primask & 0xFFu) << 8) |
            ((faultmask & 0xFFu) << 16) | ((basepri & 0xFFu) << 24);
    f[15] = REG(0xE000E010u);   /* SYST_CSR */

    uint8_t r[3 + 128 + 1];
    int o = 0;
    r[o++] = 0xF0; r[o++] = 0x7D; r[o++] = 0x0B;
    for (int i = 0; i < 16; ++i) {
        for (int sh = 28; sh >= 0; sh -= 4)
            r[o++] = (uint8_t)((f[i] >> sh) & 0xFu);
    }
    r[o++] = 0xF7;
    usb_send_frame(r, (uint32_t)o, hs);
}

static void process_frame(const uint8_t *f, uint16_t len, int hs)
{
    const uint8_t *p = 0;
    uint16_t plen = 0;
    uint8_t sc;

    if (len >= 4u && f[0] == 0xF0 && f[1] == 0x7D && f[len - 1u] == 0xF7) {
        /* Bare standalone envelope: F0 7D <cmd> <payload> F7. */
        sc = f[2];
        p = f + 3;
        plen = (uint16_t)(len - 4u);
    } else if (len >= 14u && f[0] == 0xF0 && f[1] == 0x41 && f[7] == 0x12 &&
               f[8] == 0x7D && f[len - 1u] == 0xF7) {
        /* Legacy DT1 envelope used by tr8s_monitor.py (compatibility). */
        sc = f[9];
        p = f + 12;
        plen = (uint16_t)(len - 14u);
    } else {
        return;
    }
    if (!g.configured) {
        g.configured = 1u;
        draw_status("usb-midi ok");
    }
    g.rx_frames++;

    switch (sc) {
    case 0x00:
        if (plen == 0u) do_ping(hs); else send_nak(hs);
        break;
    case 0x01:
        if (plen == 12u) do_peek(p, hs); else send_nak(hs);
        break;
    case 0x02:
        if (plen >= 10u && ((plen - 8u) & 1u) == 0u) do_poke(p, plen, hs);
        else send_nak(hs);
        break;
#if USBDIAG_ENABLE_UNSAFE
    case 0x03:
        if (plen == 40u) do_call(p, hs); else send_nak(hs);
        break;
#endif
    case 0x04:
        if (plen == 8u) do_dma(p, hs); else send_nak(hs);
        break;
    case 0x05:
        if (plen == 0u) do_status(hs); else send_nak(hs);
        break;
    case 0x06:
        if (plen >= 1u && plen <= 17u) do_lcd(p, plen, hs); else send_nak(hs);
        break;
    case 0x07:
        if (plen == 0u) do_reattach(hs); else send_nak(hs);
        break;
    case 0x08:
        if (plen == 12u) do_dma2(p, hs); else send_nak(hs);
        break;
    case 0x0A:
        do_lcd_raw(p, plen, hs);
        break;
    case 0x0B:
        if (plen == 0u) do_cpuinfo(hs); else send_nak(hs);
        break;
    case 0x0C:
        if (plen == 12u) do_dump_read(0x0C, p, hs, 0); else send_nak(hs);
        break;
    case 0x0D:
        if (plen == 12u) do_dump_read(0x0D, p, hs, 1); else send_nak(hs);
        break;
    case 0x0E:
        if (plen == 12u) do_dump_read(0x0E, p, hs, 2); else send_nak(hs);
        break;
    case 0x0F:
        if (plen == 1u) do_panel(p, plen, hs); else send_nak(hs);
        break;
    default:
        send_nak(hs);
        break;
    }
}

static void handle_setup(const uint8_t setup[8], int hs)
{
    (void)hs;
    uint8_t bm = setup[0], req = setup[1];
    uint16_t wValue = (uint16_t)setup[2] | ((uint16_t)setup[3] << 8);
    uint16_t wLength = (uint16_t)setup[6] | ((uint16_t)setup[7] << 8);

    if ((bm & 0x60u) == 0 && req == 0x06) {          /* GET_DESCRIPTOR */
        uint8_t dtype = (uint8_t)(wValue >> 8);
        uint8_t idx = (uint8_t)(wValue & 0xFF);
        const uint8_t *desc = 0;
        uint16_t dlen = 0;
        if (dtype == 0x02 && idx == 0) {
            desc = (const uint8_t *)USB_CFG_RAM;
            dlen = USB_MIDI_CFG_LEN;
        } else if (dtype == 0x07 && idx == 0) {
            desc = (const uint8_t *)USB_CFG_OTHER;
            dlen = USB_MIDI_CFG_LEN;
        } else if (usb_midi_get_descriptor(dtype, idx, &desc, &dlen) != 0) {
            usb_ep0_stall();
            return;
        }
        if (wLength < dlen) dlen = wLength;
        usb_ep0_send(desc, dlen);
        return;
    }
    if ((bm & 0x60u) == 0 && req == 0x09) {         /* SET_CONFIGURATION */
        uint8_t cfg = (uint8_t)(wValue & 0xFFu);
        g.configured = (cfg != 0u) ? 1u : 0u;
        if (g.configured) draw_status("usb-midi ok");
        usb_ep0_send(0, 0);
        return;
    }
    if ((bm & 0x80u) && req == 0x08) {              /* GET_CONFIGURATION */
        uint8_t cfg = g.configured ? 1u : 0u;
        usb_ep0_send(&cfg, 1);
        return;
    }
    if ((bm & 0x80u) && req == 0x0A) {              /* GET_INTERFACE */
        uint8_t alt = 0;
        usb_ep0_send(&alt, 1);
        return;
    }
    if ((bm & 0x60u) == 0 && (req == 0x0B || req == 0x03 || req == 0x01)) {
        /* SET_INTERFACE / SET_FEATURE / CLEAR_FEATURE (non-halt): ACK status. */
        usb_ep0_send(0, 0);
        return;
    }
    usb_ep0_stall();
}

void app_main(void)
{
    irq_off();
    rail_init();
    REG(0x40029504u) = 0x3u;
    REG(0x40028210u) = 0xB6u;
    dsb();
    pfc_replay();
    board_pinmux_aux();
    ch7_init();
    lcd_init(0x26);

    draw_centered(0x80, BUILD_PROJECT);
    draw_centered(0xC0, BUILD_VERSION);
    delay_loop(16500000u);                 /* ~3 s splash */

    draw_status("usb init...");
    usb_init();
    draw_status("usb wait...");

    g.high_speed = 1u;
    g.configured = 0u;
    usb_midi_rx_t rx;
    usb_midi_rx_init(&rx);
    uint8_t outbuf[512];

    for (;;) {
        uint32_t stat = REG(USB_INT_STAT);
        uint32_t pending = stat & (0xFF000000u & ~REG(USB_CFG));

        if (pending & INT_RESET) {
            REG(USB_INT_STAT) = ~INT_RESET;
            REG(USB_TIMING_CFG) = 0x01005F30u;
            REG(USB_EP0_CTRL) |= 3u;
            wait_bits((volatile uint32_t *)USB_EP0_CTRL, 3u, 0);
            g.configured = 0u;
            g.endpoints_ready = 0u;
            usb_program_ep_table(g.high_speed);
            usb_reset_allocated_eps();
            g.endpoints_ready = 1u;
            usb_midi_rx_init(&rx);
        }
        if (pending & INT_ENUM) {
            REG(USB_INT_STAT) = ~INT_ENUM;
            uint32_t spd = (stat >> 16) & 3u;
            g.high_speed = (uint8_t)(spd != 1u);
            usb_program_ep_table(g.high_speed);
            usb_reset_allocated_eps();
            g.endpoints_ready = 1u;
            g.configured = 0u;
            usb_midi_rx_init(&rx);
        }
        if (pending & INT_SETUP) {
            REG(USB_INT_STAT) = ~INT_SETUP;
            if (REG(USB_EP0_CTRL) & 4u) REG(USB_EP0_CTRL) &= ~4u;
            wait_bits((volatile uint32_t *)USB_EP0_STAT, 0x20000u, 1);
            (void)REG(USB_SETUP_LATCH);
            uint32_t w0 = REG(USB_EP0_OUT_FIFO);
            uint32_t w1 = REG(USB_EP0_OUT_FIFO);
            REG(USB_EP0_STAT) = 0x00E70010u;
            uint8_t setup[8];
            setup[0] = (uint8_t)(w0 & 0xFF); setup[1] = (uint8_t)((w0 >> 8) & 0xFF);
            setup[2] = (uint8_t)((w0 >> 16) & 0xFF); setup[3] = (uint8_t)((w0 >> 24) & 0xFF);
            setup[4] = (uint8_t)(w1 & 0xFF); setup[5] = (uint8_t)((w1 >> 8) & 0xFF);
            setup[6] = (uint8_t)((w1 >> 16) & 0xFF); setup[7] = (uint8_t)((w1 >> 24) & 0xFF);
            handle_setup(setup, g.high_speed);
        }
        if (pending & INT_SETCFG) {
            REG(USB_INT_STAT) = ~INT_SETCFG;
            g.configured = 1u;
            g.endpoints_ready = 1u;
            draw_status("usb-midi ok");
        }
        if (pending & INT_SOF) REG(USB_INT_STAT) = ~INT_SOF;
        if (pending & INT_SUSPEND) REG(USB_INT_STAT) = ~INT_SUSPEND;
        if (pending & INT_RESUME) REG(USB_INT_STAT) = ~INT_RESUME;

        uint32_t misc = REG(USB_EP_MISC_STAT) & 0x7Fu;
        if (misc) REG(USB_EP_MISC_STAT) = ~misc;

        if (g.endpoints_ready) {
            uint32_t st = REG(EP_STAT(EP_OUT));
            if (st & 0x00010000u) {
                REG(EP_STAT(EP_OUT)) = 0x00FA6000u;
                if (REG(EP_STAT(EP_OUT)) & 0x08u) {
                    uint32_t plen = REG(EP_OUT_LEN(EP_OUT)) & 0x7FFu;
                    if (plen > sizeof outbuf) plen = sizeof outbuf;
                    if (plen) usb_dma_read_fifo(EP_OUT_FIFO(EP_OUT), outbuf, plen);
                    REG(EP_STAT(EP_OUT)) = 0x00FB6008u;
                    dsb();
                    for (uint32_t o = 0; o + 4u <= plen; o += 4u) {
                        int r = usb_midi_rx_feed(&rx, &outbuf[o]);
                        if (r == 1) {
                            process_frame(rx.buf, rx.len, g.high_speed);
                            rx.len = 0;
                        } else if (r < 0) {
                            rx.len = 0;
                        }
                    }
                }
            }
        }

        panel_poll();
        power_switch_task();

        if (g.reattach_req) {
            g.reattach_req = 0u;
            delay_loop(300000u);            /* let the ACK reach the host */
            draw_status("usb reattach...");
            REG(USB_CFG) |= 0x20u;          /* detach D+ pull-up */
            dsb();
            delay_loop(600000u);
            /* Re-initialise the device side while detached, so a host that
             * re-enumerates without a fresh ENUM_DONE event still has a live
             * endpoint table and bulk EPs. */
            REG(USB_INT_STAT) = 0;
            REG(USB_TIMING_CFG) = 0x01005F30u;
            g.high_speed = 1u;
            g.configured = 0u;
            g.endpoints_ready = 0u;
            usb_program_ep_table(1u);
            usb_reset_allocated_eps();
            g.endpoints_ready = 1u;
            usb_midi_rx_init(&rx);
            REG(USB_CFG) &= ~0x20u;         /* attach */
            dsb();
            g.reattach_count++;
            draw_status("usb wait...");
        }
    }
}
