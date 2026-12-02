"""Milestone 6: a real device record through the firmware's own writer."""
from __future__ import annotations

import hashlib
import os

import paths
from t8pcheck import parse as parse_t8p

from . import OUT_DIR
from targets.container import (PCMT_BUF, TONE_BUF, WAVE_BUF, container_write,
                               prepare_container, prepare_payloads)
from targets.section_write import STAGING, PTN_RECORD, fw_append, stage_records
from targets.stream_table import STREAM_TABLE_INIT, attach_stream_device, install_stream_table

from fwprofile import module_profile as _profile
_P = _profile("milestones.m6_records")

# Read-only input: a unit's own export.  Nothing here writes to it.
EXPORT_LIVE = paths.EXPORT_LIVE
EXPORT_LIVE_2 = paths.EXPORT_LIVE_2
ACC_BUF = _P["ACC_BUF"]
M6_RECORDS = (0, 1, 48, 96)        # first, second, middle and last of the 97 in that export


def read_export(path):
    """(info, PTN section, [record bytes]) for the PTN section of a real device export."""
    data = open(path, "rb").read()
    info = parse_t8p(data)
    sections = [s for s in info["sections"] if s["tag"] == "PTN "]
    if len(sections) != 1:
        raise SystemExit(f"{path}: expected one PTN section, found {len(sections)}")
    ptn = sections[0]
    if ptn["stride"] != PTN_RECORD:
        raise SystemExit(f"{path}: PTN stride 0x{ptn['stride']:x}, "
                         f"expected 0x{PTN_RECORD:x}")
    if ptn["size"] != ptn["count"] * PTN_RECORD:
        raise SystemExit(f"{path}: PTN size 0x{ptn['size']:x} != count 0x{ptn['count']:x} "
                         f"* stride 0x{PTN_RECORD:x}")
    body = ptn["data"]
    return info, ptn, [bytes(body[i * PTN_RECORD:(i + 1) * PTN_RECORD])
                       for i in range(ptn["count"])]


def record_diffs(source, emitted):
    out = []
    for i in range(max(len(source), len(emitted))):
        a = source[i] if i < len(source) else None
        b = emitted[i] if i < len(emitted) else None
        if a != b:
            out.append((i, a, b))
    return out


def hexbyte(v):
    return "--" if v is None else f"{v:02x}"


def report_record(label, source, emitted):
    """Compare one record and print the verdict; return (ok, diffs)."""
    diffs = record_diffs(source, emitted)
    good = not diffs and len(source) == len(emitted)
    print(f"      {label}: {len(emitted)} B emitted vs {len(source)} B source -> "
          f"{len(diffs)} differing byte(s)  {'OK' if good else 'MISMATCH'}")
    for off, a, b in diffs[:4]:
        print(f"        first difference at record offset 0x{off:04x} "
              f"(0x{off % PTN_RECORD:04x} mod 0x{PTN_RECORD:x}): "
              f"source 0x{hexbyte(a)} emitted 0x{hexbyte(b)}")
    return good, diffs


def run(h, export=None, indices=M6_RECORDS, verbose=True):
    print("\n== milestone 6: a real device record through the firmware's own writer ==")
    export = export or EXPORT_LIVE
    if not os.path.isfile(export):
        print(f"   export not found: {export}")
        return False
    info, ptn, records = read_export(export)
    print(f"   export {os.path.basename(export)}: {len(info['data'])} bytes, PTN @0x{ptn['offset']:x}"
          f" count {ptn['count']} stride 0x{ptn['stride']:x} data-crc "
          f"{'OK' if ptn['data_ok'] else 'MISMATCH'}")
    picked = [i for i in indices if 0 <= i < len(records)]
    if not picked:
        print(f"   none of {list(indices)} is inside 0..{len(records) - 1}")
        return False
    for i in picked:
        print(f"     record {i:3d}: {records[i][:16].decode('latin-1').rstrip()!r}")

    h.files.return_fp = True
    h.files.seek_enabled = True
    ok = True
    # The canonical captures (frozen in selftest.py) are only overwritten by the default
    # run; any other export/record set goes to a name that says which one it was.
    default_run = (os.path.abspath(export) == os.path.abspath(EXPORT_LIVE)
                   and tuple(picked) == tuple(M6_RECORDS))
    suffix = "" if default_run else "_" + "_".join(
        [os.path.basename(export).replace(".t8p", "")] + [str(i) for i in picked])
    here = OUT_DIR
    res_tbl, _before, objs = install_stream_table(h)
    h.ptn_stream = objs[0]
    attach_stream_device(h)
    print(f"   stream table 0x{STREAM_TABLE_INIT:08x}: {res_tbl}; PTN stream "
          f"0x{h.ptn_stream:08x}; staging bank 0x{STAGING:08x}, record 0x{PTN_RECORD:x}")
    ok = ok and res_tbl.ok and bool(h.ptn_stream)

    print("   A. one record per writer call (index array {0}), extracted back from the file:")
    first_capture = None
    for i in picked:
        rec = records[i]
        raw_off = ptn["offset"] + 0x20 + i * PTN_RECORD      # PTN data start + i*stride
        raw_ok = info["data"][raw_off: raw_off + PTN_RECORD] == rec
        stage_records(h, [rec], [0])
        staged_ok = bytes(h.read(STAGING, PTN_RECORD)) == rec
        prepare_container(h)
        prepare_payloads(h)
        res_w, calls, acc = fw_append(h, 1)
        triples = [(off, size, src) for _s, off, size, src in calls]
        handover = triples == [(0, PTN_RECORD, STAGING)]
        h.write(ACC_BUF, acc)
        plan = [("NAME", STAGING, 0x10), ("PTN ", ACC_BUF, len(acc)),
                ("KIT ", STAGING, 0x520), ("TONE", TONE_BUF, 0x24),
                ("PCMT", PCMT_BUF, 0x40), ("WAVE", WAVE_BUF, 0x20010)]
        res_c, data, steps = container_write(h, plan)
        if first_capture is None:
            first_capture = data
        failed = [name for name, good in steps if not good]
        if not (res_w.ok and res_w.ret == 0 and handover and res_c and raw_ok and staged_ok):
            print(f"     record {i:3d}: FAILED  writer {res_w}  handover {triples}  "
                  f"container {failed}  file-read {raw_ok}  staging {staged_ok}")
            ok = False
            continue
        cinfo = parse_t8p(data)
        cptn = [s for s in cinfo["sections"] if s["tag"] == "PTN "][0]
        crcs = (cinfo["h38_ok"] and cinfo["h3c_ok"] and cinfo["size_ok"]
                and all(s["data_ok"] and s["entry_ok"] and not s["truncated"]
                        for s in cinfo["sections"]))
        print(f"     record {i:3d}  file {len(data)} B  PTN size 0x{cptn['size']:x} "
              f"count {cptn['count']} stride 0x{cptn['stride']:x}  CRCs "
              f"{'OK' if crcs else 'BAD'}")
        print(f"       export file offset 0x{raw_off:x} == source: {raw_ok}; "
              f"staging 0x{STAGING:08x} == source: {staged_ok}; firmware handover "
              f"(offset, size, src): 0x{triples[0][0]:x}, 0x{triples[0][1]:x}, "
              f"0x{triples[0][2]:08x}")
        good, _diffs = report_record(f"record {i:3d} "
                                     f"{rec[:16].decode('latin-1').rstrip()!r}",
                                     rec, cptn["data"])
        ok = ok and crcs and good

    if first_capture:
        out_path = os.path.join(here, f"m6_capture{suffix}.t8p")
        with open(out_path, "wb") as fh:
            fh.write(first_capture)
        print(f"   wrote {os.path.basename(out_path)} ({len(first_capture)} B, sha256 "
              f"{hashlib.sha256(first_capture).hexdigest()})")

    if len(picked) >= 2:
        print("   B. several records in one container via 0x6083E7F4 + index*0x5FB8:")
        sub = picked[:4]
        recs = [records[i] for i in sub]
        stage_records(h, recs, list(range(len(recs))))
        prepare_container(h)
        prepare_payloads(h)
        res_w, calls, acc = fw_append(h, len(recs))
        triples = [(off, size, src) for _s, off, size, src in calls]
        expect = [(j * PTN_RECORD, PTN_RECORD, STAGING) for j in range(len(recs))]
        handover = triples == expect
        print(f"     device calls: {len(triples)}; offsets "
              + " ".join(f"0x{off:x}" for off, _s, _src in triples)
              + f"  (expected 0x0..0x{(len(recs) - 1) * PTN_RECORD:x})")
        print(f"     each call reads 0x{PTN_RECORD:x} bytes from 0x{STAGING:08x}: {handover}")
        h.write(ACC_BUF, acc)
        plan = [("NAME", STAGING, 0x10), ("PTN ", ACC_BUF, len(acc)),
                ("KIT ", STAGING, 0x520), ("TONE", TONE_BUF, 0x24),
                ("PCMT", PCMT_BUF, 0x40), ("WAVE", WAVE_BUF, 0x20010)]
        res_c, data, steps = container_write(h, plan)
        failed = [name for name, good in steps if not good]
        if not (res_w.ok and res_w.ret == 0 and handover and res_c and len(acc) == len(recs) * PTN_RECORD):
            print(f"     FAILED  writer {res_w}  handover {handover}  container {failed}  "
                  f"appended 0x{len(acc):x} bytes")
            ok = False
        else:
            cinfo = parse_t8p(data)
            cptn = [s for s in cinfo["sections"] if s["tag"] == "PTN "][0]
            crcs = (cinfo["h38_ok"] and cinfo["h3c_ok"] and cinfo["size_ok"]
                    and all(s["data_ok"] and s["entry_ok"] and not s["truncated"]
                            for s in cinfo["sections"]))
            print(f"     file {len(data)} B  PTN size 0x{cptn['size']:x} count {cptn['count']} "
                  f"stride 0x{cptn['stride']:x}  CRCs {'OK' if crcs else 'BAD'}")
            ok = ok and crcs
            for j, i in enumerate(sub):
                emitted = cptn["data"][j * PTN_RECORD:(j + 1) * PTN_RECORD]
                good, _d = report_record(
                    f"record {i:3d} -> slot {j} "
                    f"{recs[j][:16].decode('latin-1').rstrip()!r}", recs[j], emitted)
                ok = ok and good
            out_path = os.path.join(here, f"m6_capture{suffix}_multi.t8p")
            with open(out_path, "wb") as fh:
                fh.write(data)
            print(f"   wrote {os.path.basename(out_path)} ({len(data)} B, sha256 "
                  f"{hashlib.sha256(data).hexdigest()})")

    # C. negative control: the comparison must catch a changed byte and name its offset.
    if picked:
        rec = records[picked[0]]
        at = 0x1234
        stage_records(h, [rec], [0])
        prepare_container(h)
        prepare_payloads(h)
        _res_w, _calls, acc = fw_append(h, 1)
        bad = bytearray(acc)
        bad[at] ^= 0xFF
        h.write(ACC_BUF, bytes(bad))
        plan = [("NAME", STAGING, 0x10), ("PTN ", ACC_BUF, len(bad)),
                ("KIT ", STAGING, 0x520), ("TONE", TONE_BUF, 0x24),
                ("PCMT", PCMT_BUF, 0x40), ("WAVE", WAVE_BUF, 0x20010)]
        res_c, data, _steps = container_write(h, plan)
        cinfo = parse_t8p(data)
        cptn = [s for s in cinfo["sections"] if s["tag"] == "PTN "][0]
        diffs = record_diffs(rec, cptn["data"])
        caught = (res_c and len(diffs) == 1 and diffs[0][0] == at
                  and diffs[0][2] == bad[at])
        ok = ok and caught
        print("   C. negative control: flip one accumulator byte before the payload write")
        print(f"      expected one difference at 0x{at:x}: got {len(diffs)}"
              + (f" (offset 0x{diffs[0][0]:x}, source 0x{diffs[0][1]:02x}, emitted "
                 f"0x{diffs[0][2]:02x})" if diffs else "")
              + f"  {'caught' if caught else 'NOT CAUGHT'}")

    print(f"   RESULT: {'PASS' if ok else 'FAIL'}")
    return ok
