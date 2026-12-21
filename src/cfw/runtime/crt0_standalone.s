/* crt0_standalone.s -- reset entry for a 100%-own STANDALONE image (no Roland code).
 *
 * Unlike crt0.s (a hook shim that runs in the stock caller's context), this is the
 * bootloader entry: it is the first instruction of the whole payload at the image's
 * load address (0x60000000), where the bootloader branches after loading a plaintext
 * image. Set the stack, call the feature's app_main(), and halt if it returns.
 */
    .syntax unified
    .cpu cortex-m7
    .thumb
    .section .text.crt0,"ax",%progbits
    .global _reset
    .thumb_func
_reset:
    cpsid   i                       @ mask interrupts (no vector table of our own yet)
    @ Set the stack to stock's known-good DTCM top (0x01050800). The loader's
    @ inherited SP is only shallow-valid; our app_main's deep call tree
    @ (pfc_replay, lcd_init) can overrun it.
    ldr     sp, =0x01050800
    bl      app_main
.Lhang:
    b       .Lhang
    .ltorg
