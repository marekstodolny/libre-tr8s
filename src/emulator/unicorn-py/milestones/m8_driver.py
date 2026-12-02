"""Milestone 8: run the firmware's own in-band writer driver 0x60011CD6 directly.

m3/m4 hand-drive the writer's call sequence (open -> header -> per-section entry/payload/CRC ->
close).  The firmware's own driver that performs that sequence is 0x60011CD6, called from the
.t8p export wrapper 0x6008983C as:

    r0 = [job+0x10c]  (the container object)       0x6008985c: bl 0x60011cd6
    r1 = export descriptor pointer
    r2 = section-group flag/count

This milestone sets up exactly the state m4 uses (the firmware's own stream table + a block
device + the synthetic single-pattern input + the container object), opens the container, then
calls 0x60011CD6 directly instead of replaying its steps in Python.  It asserts the *precise*
boundary the driver stops at, which is the T20 blocker (documented in
docs/analysis/internals/export-path.md, "Running the writer end-to-end", and listed in
docs/analysis/open-questions.md):

  * The driver does not merely format the file.  Its first act after building the section
    staging (0x6000F95C + 0x6000FA76) is a per-descriptor loop (0x60011D40..0x60011D58) that
    calls 0x60009698(store, pattern_index) once per pattern to read each pattern's *size* out of
    the live pattern store, accumulating the PTN section size into container+0x210.
  * 0x60009698 -> 0x60009632 builds a uT-Kernel device-access descriptor (0x60079BFE ->
    TCM 0x01008268 -> constructor 0x0100F11C) bound to the device singleton at 0x60A85940
    (a literal baked into the TCM image at 0x01008278), then dispatches the singleton's
    "attach/open" method via 0x0100DA46 (`ldr r0,[r0,#0x28]; bx r0`).
  * The harness zeroes BSS, so [0x60A85940 + 0x28] == 0 and the dispatch fetches from 0x0.

So the driver reaches the pattern-store boundary and stops there.  That store (the uT-Kernel
device object 0x60A85940 and its method table, plus the object list head the kernel init fills
at 0x010111BC) is built by boot init this harness does not run; it is not a register stub.
This milestone therefore asserts the characterized blocker rather than a produced file -- it is
the regression anchor that will flip the day the device store is modelled.

Note on 0x40105084: the T20 brief listed a fault "writing peripheral 0x40105084".  That is the
hardware CRC block's control register; it is already modelled (devices.py, CRC_DEV_CTRL), so the
driver no longer faults there -- m8 confirms the live fault is the pattern-store dispatch, not
0x40105084.
"""
from __future__ import annotations

from targets.container import (CONTAINER_OBJ, T8P_CONTAINER_OPEN, TABLE_COUNTER, WRITE_COUNTER,
                               prepare_container, prepare_payloads)
from targets.section_write import T8P_SECTION_PTN, prepare_t8p_input
from targets.stream_table import attach_stream_device, install_stream_table

from harness.memory import SCRATCH_INDEX, SCRATCH_PATH
from fwprofile import module_profile as _profile
_P = _profile("milestones.m8_driver")

DEVICE_SINGLETON = _P["DEVICE_SINGLETON"]
DISPATCH = _P["DISPATCH"]
BLOCKER_LR = _P["BLOCKER_LR"]


def run(h, verbose=True):
    print("\n== milestone 8: run the firmware's own in-band writer driver 0x60011CD6 ==")
    ok = True

    h.files.return_fp = True
    h.files.seek_enabled = True
    h.files.captured.clear()
    h.files.log.clear()
    h.files.writes = 0
    h.files.pos = 0
    h.crc_acc = 0
    h.crc_words = 0
    h.dev_bytes.clear()
    h.dev_calls.clear()

    res_tbl, _before, objs = install_stream_table(h)
    attach_stream_device(h)
    prepare_t8p_input(h)
    prepare_container(h)
    prepare_payloads(h)
    print(f"   setup: stream table {res_tbl}; stream objects installed: {all(objs)}")
    ok = ok and res_tbl.ok and all(objs)

    res_open = h.call(T8P_CONTAINER_OPEN, (h.container, SCRATCH_PATH), timeout_ms=15000)
    h.write_u32(TABLE_COUNTER, 0)
    h.write_u32(WRITE_COUNTER, 0)
    print(f"   open container 0x{T8P_CONTAINER_OPEN:08x}: {res_open}")
    ok = ok and res_open.ok and res_open.ret == 0

    # [0x60A85940 + 0x28] is the method the driver dispatches; prove it is zero (BSS).
    slot = h.read_u32(DEVICE_SINGLETON + 0x28)
    print(f"   device singleton 0x{DEVICE_SINGLETON:08x} method [+0x28] = 0x{slot:08x} "
          f"(zero in BSS -> dispatch target is null)")
    ok = ok and slot == 0

    print(f"   calling the driver 0x{T8P_SECTION_PTN:08x}(container, input, 1) directly:")
    res = h.call(T8P_SECTION_PTN, (h.container, SCRATCH_INDEX, 1), timeout_ms=60000)
    f = h.fault
    print(f"      -> {res}")
    if f:
        print(f"      fault: {f['access']} at 0x{f['address']:08x} "
              f"pc=0x{f['pc']:08x} lr=0x{f['lr']:08x}")

    # The characterized T20 blocker: the driver advances past staging into the per-descriptor
    # pattern-store loop and stops at the singleton's null method dispatch.
    blocked_as_expected = (
        (not res.ok)
        and f is not None
        and f["access"] == "fetch"
        and f["address"] == 0
        and f["lr"] == BLOCKER_LR
    )
    print(f"   driver reaches the pattern-store dispatch 0x{DISPATCH:08x} and stops at the "
          f"null method: {blocked_as_expected}")
    print(f"      (no file was produced: captured {len(h.files.captured)} bytes -- the driver "
          f"needs the live\n       pattern store 0x{DEVICE_SINGLETON:08x}, which boot init "
          f"builds and this harness does not run)")
    ok = ok and blocked_as_expected

    print(f"   RESULT: {'PASS' if ok else 'FAIL'}")
    return ok
