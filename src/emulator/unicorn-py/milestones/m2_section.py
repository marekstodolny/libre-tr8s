"""Milestone 2: .t8p writer 0x6000FA76 with the file API stubbed."""
from __future__ import annotations

import hashlib

from harness.devices import prepare_sink
from targets.container import T8P_CONTAINER_CLOSE, T8P_CONTAINER_OPEN
from targets.section_write import CONTAINER, T8P_SECTION_PTN, T8P_WRITER, prepare_t8p
from harness.memory import SCRATCH_CTX, SCRATCH_INDEX, SCRATCH_PATH


def report_t8p(h, title, results):
    print(f"   -- {title} --")
    for name, res in results:
        print(f"   {name}: {res}")
    print(f"   file API calls: {len(h.files.log)}; bytes captured from the sink: "
          f"{len(h.sink_bytes)}")
    for op, detail in h.files.log[:8]:
        print(f"     {op}: {detail}")
    for off, size, src in h.sink_calls[:8]:
        print(f"     sink-write(offset=0x{off:x}, size=0x{size:x}, src=0x{src:08x})")
    st = SCRATCH_CTX
    kit_count = int.from_bytes(h.read(st + 2, 2), "little")
    print(f"   section struct @0x{st:08x}: ptn_count={h.read_u8(st)} "
          f"kit_count={kit_count} list=0x{h.read_u32(st + 4):08x} "
          f"kitlist=0x{h.read_u32(st + 8):08x}")
    cont = h.read(CONTAINER, 0x40)
    print(f"   container @0x{CONTAINER:08x} first 0x40: {cont.hex()}")
    if h.sink_bytes:
        data = bytes(h.sink_bytes)
        print(f"   sink bytes: {len(data)} (0x{len(data):x}), "
              f"sha256 = {hashlib.sha256(data).hexdigest()}")
        print(h.hexdump(data[:32]))
    return bytes(h.sink_bytes)


def run(h, verbose=True):
    print("\n== milestone 2: .t8p writer 0x6000FA76 with the file API stubbed ==")
    out = b""

    # (a) the literal request: writer entry with a prepared accumulator at 0x6074AF2C
    prepare_t8p(h)
    res = h.call(T8P_WRITER, (SCRATCH_CTX, SCRATCH_INDEX, 1), timeout_ms=10000)
    out = report_t8p(h, "a) direct call, accumulator at 0x6074AF2C as-is",
                           [("0x6000FA76(&struct, idx=[0], n=1)", res)]) or out

    # (b) let the firmware's own container-open helper build the stream object
    prepare_t8p(h)
    res_open = h.call(T8P_CONTAINER_OPEN, (CONTAINER, SCRATCH_PATH), timeout_ms=10000)
    if res_open.ok and res_open.ret == 0:
        res = h.call(T8P_SECTION_PTN, (CONTAINER, SCRATCH_INDEX, 1), timeout_ms=20000)
        res2 = h.call(T8P_CONTAINER_CLOSE, (CONTAINER,), timeout_ms=10000)
        extra = [("0x60011CD6(container, idx=[0], n=1)", res),
                 ("0x6000CD78(container)", res2)]
    else:
        extra = [("container not opened -> section call skipped", res_open)]
    out = report_t8p(h, 'b) after 0x6000CD38(container, "tr8s_ptn.t8p")',
                           [("0x6000CD38(container, filename)", res_open)] + extra) or out

    # (c) fabricate the stream object the container expects and let the writer run
    pattern = prepare_t8p(h)
    prepare_sink(h, CONTAINER)
    res = h.call(T8P_WRITER, (SCRATCH_CTX, SCRATCH_INDEX, 1), timeout_ms=20000)
    out = report_t8p(h, "c) same call with a synthetic stream object at 0x60850000",
                           [("0x6000FA76(&struct, idx=[0], n=1)", res)]) or out
    if out:
        ptn, second = out[:0x5FB8], out[0x5FB8:]
        print(f"   check: first 0x5FB8 bytes equal staging[0x0:0x5FB8]: "
              f"{ptn == pattern}")
        print(f"   check: next  0x520  bytes equal staging[0x0:0x520]:  "
              f"{second == pattern[:0x520]}")
        kitlist = h.read_u32(SCRATCH_CTX + 8)
        if kitlist:
            vals = [int.from_bytes(h.read(kitlist + 2 * i, 2), "little") for i in range(11)]
            print("   kit index list: " + " ".join(f"0x{v:x}" for v in vals))
    return bool(out)
