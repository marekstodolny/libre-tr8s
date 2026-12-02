"""Milestone 7: the per-family section loaders."""
from __future__ import annotations

import hashlib
import os

from t8pcheck import parse as parse_t8p

from . import OUT_DIR
from harness.memory import IMAGE_BASE
from targets.container import CONTAINER_OBJ
from targets.container_read import (JOB_CLASS, JOB_OPEN, JOB_STEP, KIT_BANK_T8K, PTN_BANK,
                                    PTN_RECORD_READ, T8P_JOB, T8P_READER, import_job,
                                    thumb_bl_target)
from targets.section_write import PTN_RECORD
from harness.memory import SCRATCH_PATH


def run(h, verbose=True):
    print("\n== milestone 7: the per-family section loaders ==")
    ok = True

    print("   A. what the three published addresses actually are:")
    bodies = []
    for entry, vt, given, name in JOB_CLASS:
        body = h.image[entry - IMAGE_BASE: entry - IMAGE_BASE + 0x34]
        bodies.append(body)
        print(f"      {name}: 0x{given:08x} = entry 0x{entry:08x} + 0x{given - entry:x} "
              f"(the `bl 0x6000C7C2` inside it); job vtable 0x{vt:08x}")
    # Everything before the reader call, plus its two prefix halfwords, is position
    # independent; only the BL displacement at +0x14 differs (it is a different call site).
    prefix = all(b[:0x14] == bodies[0][:0x14] for b in bodies)
    targets = [thumb_bl_target(h, entry + 0x14) for entry, _vt, _g, _n in JOB_CLASS]
    print(f"      the first 0x14 bytes are identical: {prefix} "
          f"(sha256 {hashlib.sha256(bodies[0][:0x14]).hexdigest()[:16]}...)")
    print("      the 4 bytes at +0x14 in each are a BL to: "
          + " ".join(f"0x{t:08x}" for t in targets)
          + f"  (all 0x6000C7C2: {all(t == T8P_READER for t in targets)})")
    ok = ok and prefix and all(t == T8P_READER for t in targets)

    here = OUT_DIR
    m6_path = os.path.join(here, "m6_capture.t8p")
    if not os.path.isfile(m6_path):
        print("   m6_capture.t8p missing -- run `emu.py m6` first")
        return False
    payload = open(m6_path, "rb").read()
    cinfo = parse_t8p(payload)
    cptn = [s for s in cinfo["sections"] if s["tag"] == "PTN "][0]
    kit = [s for s in cinfo["sections"] if s["tag"] == "KIT "][0]
    h.files.return_fp = True
    h.files.seek_enabled = True

    print(f"   B. run the open half of each loader over the emulator's own file "
          f"({os.path.basename(m6_path)}, {len(payload)} B):")
    for entry, vt, given, name in JOB_CLASS:
        import_job(h, vt)
        h.files.load_file(payload)
        res = h.call(entry, (T8P_JOB, SCRATCH_PATH), timeout_ms=30000)
        good = res.ok and res.ret == 1 and h.read_u8(T8P_JOB + 0x118) == 1
        ok = ok and good
        print(f"      0x{entry:08x}(job, \"tr8s_ptn.t8p\") -> r0=0x{(res.ret or 0):08x}  "
              f"job+0x118={h.read_u8(T8P_JOB + 0x118)}  {'accepted' if good else 'FAILED'}"
              + ("" if res.ok else f"  [{res}]"))

    multi_path = os.path.join(here, "m6_capture_multi.t8p")
    copy_path = multi_path if os.path.isfile(multi_path) else m6_path
    copy_payload = open(copy_path, "rb").read()
    copy_info = parse_t8p(copy_payload)
    copy_ptn = [s for s in copy_info["sections"] if s["tag"] == "PTN "][0]
    print(f"   C. the record copy the .t8p import path uses, over "
          f"{os.path.basename(copy_path)} ({copy_ptn['count']} PTN record(s)):")
    print("      0x60010EC0(container, index, flag) -> 0x6000C904(container, sec=1, rec,")
    print("      buf=0x6083E7F4, flag) -> seek + fread + entry+0x18 data CRC + memcpy -> 0x6072A974")
    import_job(h, JOB_CLASS[0][1])
    h.files.load_file(copy_payload)
    res_open = h.call(JOB_OPEN, (T8P_JOB, SCRATCH_PATH), timeout_ms=30000)
    count = copy_ptn["count"]
    for i in range(count):
        h.write(PTN_BANK, b"\xAA" * PTN_RECORD)
        res = h.call(PTN_RECORD_READ, (CONTAINER_OBJ, i, 0), timeout_ms=60000)
        got = bytes(h.read(PTN_BANK, PTN_RECORD))
        want = copy_ptn["data"][i * PTN_RECORD:(i + 1) * PTN_RECORD]
        good = res.ok and res.ret == 0 and got == want
        ok = ok and good
        print(f"      record {i}: 0x60010EC0 -> r0=0x{(res.ret or 0):08x}; "
              f"0x{PTN_BANK:08x} {'== the file record' if good else 'MISMATCH'}")
    h.write(PTN_BANK, b"\xAA" * PTN_RECORD)
    res_bad = h.call(PTN_RECORD_READ, (CONTAINER_OBJ, count, 0), timeout_ms=60000)
    rejected = res_bad.ok and res_bad.ret != 0
    untouched = bytes(h.read(PTN_BANK, 16)) == b"\xAA" * 16
    print(f"      record {count} (== entry count) -> "
          f"{('r0=0x%08x' % (res_bad.ret or 0)) if res_bad.ok else 'fault'}; destination "
          f"{'untouched' if untouched else 'written'}: {'rejected' if rejected else 'ACCEPTED'}")
    ok = ok and rejected and untouched

    print("   D. the next-level driver 0x600895C4 (it calls 0x6008974C itself):")
    import_job(h, JOB_CLASS[0][1])
    h.files.load_file(payload)
    res_step = h.call(JOB_STEP, (T8P_JOB, 0), timeout_ms=60000)
    dest = bytes(h.read(KIT_BANK_T8K, 0x520))
    print(f"      0x600895C4(job, 0) -> "
          f"{('r0=0x%08x' % (res_step.ret or 0)) if res_step.ok else res_step}; job+4="
          f"0x{h.read_u32(T8P_JOB + 4):x}; 0x{KIT_BANK_T8K:08x} == the container's KIT "
          f"payload: {dest == kit['data'][:0x520]}")
    print("      it does not perform the .t8p PTN walk: it dispatches to 0x6000FDBC, which "
          "reads the 5-row\n      .t8k stride table 0x6008C388 and copies 0x520-byte KIT "
          "records -- the wrapper trio is shared\n      by both container families.")

    print("   minimum state that made the copy work:")
    print("      container 0x60866020: +0 = real vtable 0x600BE92C (slot 0 = magic getter "
          "0x6007BAA8,\n         slot 1 = 0x6007BAB4 == container+0x14C+0x20*i), +0x10C "
          "header, +0x14C 6x0x20 entry cache,\n         +4 FILE* from the firmware's own open")
    print("      [0x6025762C] = 0 (0x6000C64C refuses with 0xFFFFEF36 when set)")
    print("      job 0x60867000: +0 vtable 0x600C1E8C, +8 path, +0x110 container, +0x118 0")
    print("      file layer: open/fread/fseek/close stubs, seek enabled, position starts at 0")
    print("   not run: the .t8p import *task* above 0x60010EC0 (its call sites are "
          "0x60010F40/0x60011132/\n      0x600111DE); that task object is built by firmware "
          "init this harness does not run, so the\n      per-record helper is driven directly")
    print(f"   RESULT: {'PASS' if ok else 'FAIL'}")
    return ok
