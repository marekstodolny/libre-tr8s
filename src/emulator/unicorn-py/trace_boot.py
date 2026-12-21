#!/usr/bin/env python3
"""trace_boot.py -- MMIO write tracer for the cold peripheral bring-up.

Maps the peripheral space RW (so accesses don't fault), hooks every write in the
peripheral/system range, and calls a chosen init function, printing the ordered
register writes.  Reused to discover what stock does cold that our bare image skips.

Usage:  python3 trace_boot.py 0x60000774 [0x<arg0> ...]
Env:    TR8S_IMAGE   path to plaintext app image (default paths.IMAGE)
        FILL         read-fill byte for peripheral regs (default 00; try FF for ready bits)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths
from harness import Harness
from unicorn import UC_HOOK_MEM_WRITE, UC_PROT_ALL
from unicorn.arm_const import UC_ARM_REG_PC

PERIPH = [
    (0x40000000, 0x00060000, "periph"),   # DMAC/serial/GPIO/clock/PWM
    (0xE0000000, 0x00010000, "cortex-m"), # SCB/SysTick/NVIC
]

def main():
    func = int(sys.argv[1], 0)
    args = [int(a,0) for a in sys.argv[2:]]
    fill = int(os.environ.get("FILL","00"),16)
    img = os.environ.get("TR8S_IMAGE", paths.IMAGE)

    h = Harness(img)
    uc = h.uc
    for base,size,_ in PERIPH:
        uc.mem_map(base, size, UC_PROT_ALL)
        if fill:
            uc.mem_write(base, bytes([fill])*size)

    writes = []
    def on_write(uc, access, address, size, value, ud):
        pc = uc.reg_read(UC_ARM_REG_PC)
        writes.append((pc, address, size, value & ((1<<(8*size))-1)))
        return True
    for base,size,_ in PERIPH:
        uc.hook_add(UC_HOOK_MEM_WRITE, on_write, begin=base, end=base+size-1)

    # run
    res = h.call(func, tuple(args), timeout_ms=20000)
    print(f"# call 0x{func:08x} args={[hex(a) for a in args]} -> {res}")
    print(f"# {len(writes)} peripheral/system writes (in order):")
    for pc,addr,size,val in writes:
        print(f"  pc=0x{pc:08x}  [0x{addr:08x}] <- 0x{val:0{size*2}x}  ({size}B)")

if __name__ == "__main__":
    main()
