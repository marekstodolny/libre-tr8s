---
title: Interrupt dispatch
summary: How the TR-8S app vectors interrupts — a runtime-installed handler table, not the static image vector table, dispatched through one IPSR-indexed wrapper.
status: draft
sources:
  - our decrypted v3.00 app image (addresses only); blind cross-check on the same image
parent: Internals
grand_parent: Analysis
nav_order: 17
---

# Interrupt dispatch

How does an interrupt on the main CPU reach its handler? **Not** through the vector table baked
into the image — that table is not the one in force at run time. [observed]

## Handlers are installed at run time

The kernel builds the live interrupt-handler table in RAM during bring-up. The app contributes
about **twenty install sites**, each a call through a single `movw/movt` + `bx` veneer into the
kernel module. The call shape — an interrupt number in the first argument and a small
`{attribute, handler}` struct in the second — is that of the µT-Kernel `tk_def_int` service.
[observed; the service identity is **inferred** from the argument shape, since the veneer's target
lies in the kernel module, outside the app image.]

The handler addresses passed at these sites point into the kernel module's address range, and the
live handler table itself sits in the kernel's RAM region — so it is populated at run time and is
absent from the static image. [observed]

## One wrapper, indexed by IPSR

All of these handlers funnel through a single high-level-language entry wrapper. It:

1. bumps a nesting counter,
2. reads the active exception number from the Cortex-M **IPSR** and subtracts **16** — turning the
   exception number into a plain IRQ index (ARMv7-M vectors are `16 + IRQ`),
3. loads the handler for that index from the runtime table and calls it,
4. decrements the counter and returns. [observed]

The subtract-16 is the tell that the numbers the app passes at install time are **NVIC IRQ
numbers**, not raw vector indices.

## NVIC numbering

The install sites pass NVIC IRQ numbers directly: negative values are routed to the system-handler
priority registers (SCB), non-negative ones to the NVIC priority bytes. Two high numbers seen on
the install path are **0xBE and 0xBF (190, 191)**, which map to vector indices **206 and 207**
(`16 + IRQ`). [observed in the app image; what hardware sources drive IRQ 190/191 is not visible
here — unknown.]

## Known / inferred / unknown

- **Known (observed):** the live vector/handler table is built in kernel RAM at run time, not taken
  from the static image; ~20 app-side install sites through one kernel veneer; the shared wrapper
  derives its index as `IPSR − 16`; install numbers are NVIC IRQ numbers; 0xBE/0xBF → indices
  206/207.
- **Inferred:** the install service is `tk_def_int` (argument shape; the callee is in the kernel
  module).
- **Unknown:** the boot path that reaches the install sites; which hardware blocks raise IRQ
  190/191.

See also: [TCM module](tcm-module.md) — the kernel module these handlers live in — and
[RTOS tasks](rtos-tasks.md), where an event-flag wait-dispatch loop takes over once a handler
signals.
