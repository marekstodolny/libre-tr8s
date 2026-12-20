/* crt0 — entry shim for an injected CFW body.
 * A hook body runs in the caller's context, so preserve callee-saved regs
 * and lr, call the C entry (feature_main), restore, and return.
 * Placed first in the body (.text.crt0), so the body's first byte is _start.
 */
    .syntax unified
    .thumb
    .section .text.crt0,"ax",%progbits
    .global _start
    .thumb_func
_start:
    push    {r4-r11, lr}    @ 9 registers = 36 bytes
    sub     sp, #4          @ pad to 8-byte AAPCS stack alignment before calling C
    bl      feature_main    @ r0..r3 still carry the displaced call's arguments
    add     sp, #4
    pop     {r4-r11, lr}
    bx      lr
