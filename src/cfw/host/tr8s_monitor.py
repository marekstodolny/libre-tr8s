#!/usr/bin/env python3
# tr8s_monitor.py — host-side client for the TR-8S USB-MIDI SysEx remote monitor.
# Clean-room (our code). Stdlib-only core; the real MIDI transport uses `mido` if present.
#
# REQUESTS ride a real TR-8S Roland exclusive envelope so the firmware's SysEx router delivers
# them to the monitor hook (a bare F0 7D request is dropped upstream by the manufacturer-ID router
# and never reaches the hook).  REPLIES stay in the monitor's own F0 7D ... envelope.
# Header = F0 41 10 00 00 00 48 7D  (Roland, dev 0x10, model 00 00 00 48, magic 0x7D in the command
# slot); the sub-command is the next byte, payload follows (see monitor-protocol-design.md):
#   PING  HDR 00 F7                                      -> F0 7D 00 <ver> F7
#   PEEK  HDR 01 nib(addr:4,BE) nib(len:2,BE) F7          -> F0 7D 01 nib(bytes) F7
#   POKE  HDR 02 nib(addr:4,BE) nib(data) F7              -> F0 7D 02 nib(count:2,BE) F7  (ACK)
#   CALL  HDR 03 nib(addr:4,BE) nib(r0..r3:4,BE each) F7  -> F0 7D 03 nib(r0_ret:4,BE) F7
#   NAK (any gated/malformed request)                    -> F0 7D 7E F7
# nibbleize: each byte -> two 7-bit-legal bytes (b>>4, b&0xF).
#
# The device enforces the safety gates itself (register/device space reads+writes+calls are NAK'd,
# TCM writes NAK'd, length caps). This client ALSO refuses register/device space before sending
# (defense in depth; honours "register/device space never blind-read"). Flashing is the owner's.

import sys

SYSEX_ID = 0x7D                 # reply envelope ID, and our reserved-address marker byte
C_PING, C_PEEK, C_POKE, C_CALL, C_DMA = 0x00, 0x01, 0x02, 0x03, 0x04
NAK = bytes([0xF0, SYSEX_ID, 0x7E, 0xF7])
# Request transport: a genuine TR-8S Roland DT1 (model 00 00 00 45, command 0x12) on the CTRL
# port, confirmed accepted by the unit. 4-byte DT1 address = 7D <subcmd> 00 00; 0x7D is our
# reserved marker (no real param uses it). Payload rides as DT1 data; a valid Roland checksum
# is required (a bad checksum is dropped by the firmware). Replies come back as F0 7D ... .
ROLAND_HDR = bytes([0xF0, 0x41, 0x10, 0x00, 0x00, 0x00, 0x45, 0x12])


def rck(body):
    """Roland checksum byte over the DT1 address+data region."""
    return (0x80 - (sum(body) & 0x7F)) & 0x7F


def _dt1(subcmd, payload=b""):
    body = bytes([SYSEX_ID, subcmd, 0x00, 0x00]) + bytes(payload)   # address(4) + data
    return ROLAND_HDR + body + bytes([rck(body), 0xF7])

# Device allow-regions (real-device bounds; the monitor stub uses these).
SDRAM = (0x60000000, 0x61000000)
TCM   = (0x01000000, 0x01050000)
SRAM  = (0x20000000, 0x200C0000)
PEEK_CAP = 0x80
POKE_CAP = 0x40

# Register/device space the guardrail forbids touching blind.
FORBIDDEN = ((0x40000000, 0x50000000), (0xE0000000, 0xE0010000))


class MonitorError(Exception):
    pass


class MonitorNak(MonitorError):
    """Device replied NAK (gated or malformed request)."""


class GuardrailError(MonitorError):
    """Host refused to send a request into register/device space."""


class MonitorDead(Exception):
    """The device went silent for too long -- the USB-MIDI link looks wedged (the known
    transient after a flash). Deliberately NOT a MonitorError subclass, so a caller's
    `except MonitorError:` retry loop breaks out of it instead of retrying forever."""


def _in(region, addr, n):
    lo, hi = region
    return lo <= addr and addr + n <= hi


def _forbidden(addr, n):
    for lo, hi in FORBIDDEN:
        if addr < hi and addr + max(n, 1) > lo:
            return True
    return False


# ---- machine-global hardware mutex -------------------------------------------------
# There is ONE real TR-8S on ONE host. A git worktree gives each checkout its own tree,
# so a repo-relative lockfile would be a DIFFERENT inode per worktree and would NOT
# serialise. This lock lives at a fixed ABSOLUTE path (override: $TR8S_MONITOR_LOCK), so
# every process on the machine -- any worktree, any venv -- contends on the SAME inode.
# flock(2) is advisory and the kernel releases it when the holder dies, so a crash or
# kill never wedges the unit (no stale-lock cleanup to get wrong). Guards only our own
# tools: anything that drives the port through this client waits its turn; a rogue
# process that opens CoreMIDI directly is out of scope (use this client).
import os as _os
import errno as _errno

LOCK_PATH = _os.environ.get("TR8S_MONITOR_LOCK") or _os.path.join(
    _os.path.expanduser("~"), ".cache", "tr8s", "monitor.lock")


class HardwareBusy(MonitorError):
    """Another process holds the TR-8S and the wait timed out / was declined."""


class HardwareLock:
    """Exclusive, machine-global advisory lock taken around real-device access.

    Use as a context manager, or .acquire()/.release(). Blocks (announcing who holds
    it) until the unit is free; honours $TR8S_LOCK_TIMEOUT (seconds) to cap the wait and
    $TR8S_LOCK_FORCE=1 to bypass (you assert you are the only one touching the unit)."""

    def __init__(self, label="", timeout="env", poll=0.4, announce_every=10.0):
        self.label = label or " ".join(sys.argv[1:]) or "(session)"
        if timeout == "env":
            env = _os.environ.get("TR8S_LOCK_TIMEOUT")
            if env in (None, ""):
                timeout = 60.0            # bounded default: surface a stuck lock, never hang forever
            elif env in ("inf", "none"):
                timeout = None            # explicit opt-in to wait indefinitely
            else:
                timeout = float(env)
        self.timeout = timeout
        self.poll = poll
        self.announce_every = announce_every
        self.fd = None

    def _holder(self):
        try:
            with open(LOCK_PATH) as f:
                return f.read().strip() or "(unknown)"
        except OSError:
            return "(unknown)"

    def acquire(self):
        if _os.environ.get("TR8S_LOCK_FORCE") == "1":
            sys.stderr.write("tr8s: TR8S_LOCK_FORCE=1 -- bypassing the hardware lock.\n")
            sys.stderr.flush()
            return self
        import fcntl
        import time
        d = _os.path.dirname(LOCK_PATH)
        if d:
            _os.makedirs(d, exist_ok=True)
        self.fd = _os.open(LOCK_PATH, _os.O_RDWR | _os.O_CREAT, 0o644)
        start = time.time()
        waited = False
        last_announce = -1e9
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (_errno.EWOULDBLOCK, _errno.EAGAIN):
                    raise
                now = time.time()
                if now - last_announce >= self.announce_every:
                    sys.stderr.write("tr8s: unit BUSY -- another monitor session holds it "
                                     f"[{self._holder()}]; waiting for its turn...\n")
                    sys.stderr.flush()
                    last_announce = now
                    waited = True
                if self.timeout is not None and now - start > self.timeout:
                    _os.close(self.fd)
                    self.fd = None
                    raise HardwareBusy(f"TR-8S still held after {self.timeout:.0f}s "
                                       f"[{self._holder()}]")
                time.sleep(self.poll)
        try:                                   # stamp who/what, for the next waiter's message
            _os.ftruncate(self.fd, 0)
            _os.lseek(self.fd, 0, 0)
            _os.write(self.fd, (f"pid={_os.getpid()} "
                                f"since={time.strftime('%Y-%m-%d %H:%M:%S')} "
                                f"cmd={self.label}").encode()[:200])
            _os.fsync(self.fd)
        except OSError:
            pass
        if waited:
            sys.stderr.write("tr8s: unit acquired -- our turn now.\n")
            sys.stderr.flush()
        return self

    def release(self):
        if self.fd is not None:
            import fcntl
            try:
                _os.ftruncate(self.fd, 0)
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                _os.close(self.fd)
                self.fd = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *a):
        self.release()


def nib(bs):
    out = bytearray()
    for b in bs:
        out += bytes((b >> 4, b & 0xF))
    return bytes(out)


def denib(bs):
    if len(bs) % 2:
        raise MonitorError("odd nibble count")
    return bytes(((bs[i] << 4) | bs[i + 1]) for i in range(0, len(bs), 2))


# ---- frame builders (identical to the proven emu-check encodings) ----
def ping_frame():
    return _dt1(C_PING)


def peek_frame(addr, n):
    return _dt1(C_PEEK, nib(addr.to_bytes(4, "big")) + nib(n.to_bytes(2, "big")))


def poke_frame(addr, data):
    return _dt1(C_POKE, nib(addr.to_bytes(4, "big")) + nib(bytes(data)))


def call_frame(addr, r0=0, r1=0, r2=0, r3=0):
    payload = nib(addr.to_bytes(4, "big"))
    for r in (r0, r1, r2, r3):
        payload += nib((r & 0xFFFFFFFF).to_bytes(4, "big"))
    return _dt1(C_CALL, payload)


def dma_frame(src):
    return _dt1(C_DMA, nib(src.to_bytes(4, "big")))


def _unwrap(reply, cmd):
    """Validate F0 7D <cmd> ... F7, return the inner nibble payload; raise MonitorNak on NAK."""
    if reply == NAK:
        raise MonitorNak()
    if len(reply) < 4 or reply[0] != 0xF0 or reply[1] != SYSEX_ID or reply[-1] != 0xF7:
        raise MonitorError(f"malformed reply {reply.hex()}")
    if reply[2] != cmd:
        raise MonitorError(f"reply cmd 0x{reply[2]:02x} != expected 0x{cmd:02x} ({reply.hex()})")
    return reply[3:-1]


# ---- transports ----
class Transport:
    """Send one SysEx frame (F0..F7) and return the device's reply frame."""
    def xfer(self, frame: bytes) -> bytes:
        raise NotImplementedError


class MockDevice(Transport):
    """In-process device that mirrors the monitor stub's behaviour, for host tests.
    Backing store is a flat byte dict over the allow-regions; forbidden regions fault (NAK)."""
    VERSION = bytes([0xF0, SYSEX_ID, C_PING, 0x03, 0x00, 0x06, 0xF7])   # 0x0306 TCM-engine hook build

    def __init__(self):
        self.mem = {}

    def _readable(self, a, n):
        return _in(SDRAM, a, n) or _in(TCM, a, n) or _in(SRAM, a, n)

    def _writable(self, a, n):
        return _in(SDRAM, a, n) or _in(SRAM, a, n)   # TCM refused for writes

    def _callable(self, a):
        return _in(SDRAM, a, 1) or _in(TCM, a, 1)    # SDRAM/TCM only

    def xfer(self, f):
        # a monitor request is a DT1 (cmd 0x12) with our 0x7D marker at byte 8; subcmd at byte 9,
        # payload is the DT1 data [12 : -2] (bytes 10-11 are address filler, [-2] is the checksum).
        if len(f) < 14 or f[0] != 0xF0 or f[1] != 0x41 or f[7] != 0x12 or f[8] != SYSEX_ID or f[-1] != 0xF7:
            return b""   # not a monitor frame -> passthrough, no reply
        cmd, body = f[9], f[12:-2]
        if cmd == C_PING:
            return self.VERSION if not body else b""
        if cmd == C_PEEK:
            if len(body) != 12:
                return b""
            addr = int.from_bytes(denib(body[:8]), "big"); n = int.from_bytes(denib(body[8:12]), "big")
            if n > PEEK_CAP or not self._readable(addr, n):
                return NAK
            data = bytes(self.mem.get(addr + i, 0) for i in range(n))
            return bytes([0xF0, SYSEX_ID, C_PEEK]) + nib(data) + bytes([0xF7])
        if cmd == C_POKE:
            if len(body) < 8 or len(body) % 2:
                return b""
            addr = int.from_bytes(denib(body[:8]), "big"); data = denib(body[8:])
            if len(data) > POKE_CAP or not self._writable(addr, len(data)):
                return NAK
            for i, b in enumerate(data):
                self.mem[addr + i] = b
            return bytes([0xF0, SYSEX_ID, C_POKE]) + nib(len(data).to_bytes(2, "big")) + bytes([0xF7])
        if cmd == C_CALL:
            if len(body) != 40:
                return b""
            addr = int.from_bytes(denib(body[:8]), "big")
            if not self._callable(addr):
                return NAK
            # the mock can't execute; echo a deterministic "return" = low word of addr for the test
            ret = addr & 0xFFFFFFFF
            return bytes([0xF0, SYSEX_ID, C_CALL]) + nib(ret.to_bytes(4, "big")) + bytes([0xF7])
        return b""


class MidoTransport(Transport):
    """Real USB-MIDI transport via `mido`. The TR-8S accepts Roland SysEx and replies on the
    CTRL port, so by default we send on CTRL and listen on every TR-8S input port."""
    def __init__(self, port_name=None, timeout=1.0, lock=True):
        # Take the machine-global hardware lock BEFORE opening the port, so we never
        # grab the MIDI port until it is our turn. Held until this process exits (the
        # kernel drops the flock); .close() releases it early for a long-lived session.
        self.lock = HardwareLock().acquire() if lock else None
        try:
            import mido  # noqa
            import time as _time
            self.mido = mido
            self.timeout = timeout
            # No-progress watchdog: if no SUCCESSFUL reply arrives for this many seconds
            # (across however many 1s per-call timeouts), the link is treated as wedged and
            # xfer raises MonitorDead. A long but healthy sweep keeps completing xfers, so it
            # never trips; only a genuinely silent device does. Override: $TR8S_IDLE_TIMEOUT.
            _idle = _os.environ.get("TR8S_IDLE_TIMEOUT")
            self.idle_timeout = float(_idle) if _idle not in (None, "") else 12.0
            self._last_ok = _time.monotonic()
            outs = mido.get_output_names()
            ins = mido.get_input_names()
            if port_name:
                out_name = next((n for n in outs if port_name in n), port_name)
                in_names = [n for n in ins if port_name in n] or [port_name]
            else:
                out_name = next((n for n in outs if "CTRL" in n), outs[0] if outs else None)
                in_names = [n for n in ins if "TR-8S" in n] or ([ins[0]] if ins else [])
            if out_name is None or not in_names:
                raise MonitorError("no TR-8S MIDI ports; is USB connected?")
            self.out = mido.open_output(out_name)
            self.inps = [mido.open_input(n) for n in in_names]
            self._drain(settle=0.25)   # flush any leftover replies from a prior/other session
        except BaseException:
            if self.lock is not None:
                self.lock.release()
                self.lock = None
            raise

    def close(self):
        """Release the hardware lock (lets the next waiter in). MIDI ports are left for
        interpreter shutdown -- closing rtmidi ports mid-run hangs on macOS (see __main__)."""
        if getattr(self, "lock", None) is not None:
            self.lock.release()
            self.lock = None

    def _drain(self, settle=0.0):
        """Discard any buffered inbound SysEx (stragglers from a prior request or another
        session at mutex handoff). With settle>0, wait that long first so an in-flight late
        reply lands and is flushed too."""
        import time
        if settle:
            time.sleep(settle)
        for i in self.inps:
            for _ in i.iter_pending():
                pass

    def xfer(self, frame):
        import time
        # Which reply cmd belongs to THIS request: a monitor DT1 carries the subcmd at byte 9,
        # and the device echoes it at reply byte 2. Matching lets us skip a stale/mismatched
        # reply (a leftover from another session or a prior request) instead of pairing it with
        # this request and desyncing the whole stream by one.
        expected = frame[9] if (len(frame) >= 14 and frame[7] == 0x12
                                and frame[8] == SYSEX_ID) else None
        self._drain()
        self.out.send(self.mido.Message("sysex", data=list(frame[1:-1])))
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            for i in self.inps:
                for msg in i.iter_pending():
                    if msg.type != "sysex":
                        continue
                    data = msg.data
                    if expected is not None and (len(data) < 2 or data[1] != expected):
                        continue                               # stale reply -> drain, keep waiting
                    self._last_ok = time.monotonic()      # progress: reset the watchdog
                    return bytes([0xF0]) + bytes(data) + bytes([0xF7])
            time.sleep(0.002)
        idle = time.monotonic() - self._last_ok
        if idle > self.idle_timeout:
            raise MonitorDead(
                f"TR-8S stopped replying for {idle:.0f}s -- the USB-MIDI link looks hung "
                f"(a known transient, usually right after a flash). Aborted and released the "
                f"hardware lock; just run it again.")
        raise MonitorError("timeout waiting for device reply")


# ---- client ----
class Tr8sMonitor:
    def __init__(self, transport: Transport):
        self.t = transport

    def ping(self):
        r = self.t.xfer(ping_frame())
        if len(r) < 4 or r[0] != 0xF0 or r[1] != SYSEX_ID or r[2] != C_PING:
            raise MonitorError(f"bad ping reply {r.hex()}")
        return r   # opaque version marker

    def peek(self, addr, n, force=False):
        if not force and _forbidden(addr, n):
            raise GuardrailError(f"refusing PEEK into register/device space 0x{addr:08x} "
                                 f"(pass force=True for a deliberate aperture read; firmware gates writes/calls)")
        if n > PEEK_CAP:
            raise MonitorError(f"len {n} > cap {PEEK_CAP}")
        return denib(_unwrap(self.t.xfer(peek_frame(addr, n)), C_PEEK))

    def poke(self, addr, data, force=False):
        data = bytes(data)
        if not force and _forbidden(addr, len(data)):
            raise GuardrailError(f"refusing POKE into register/device space 0x{addr:08x} "
                                 f"(pass force=True for a deliberate aperture write; the write-probe "
                                 f"restores the original bytes)")
        if len(data) > POKE_CAP:
            raise MonitorError(f"len {len(data)} > cap {POKE_CAP}")
        return int.from_bytes(denib(_unwrap(self.t.xfer(poke_frame(addr, data)), C_POKE)), "big")

    def call(self, addr, r0=0, r1=0, r2=0, r3=0):
        if _forbidden(addr, 1):
            raise GuardrailError(f"refusing CALL into register/device space 0x{addr:08x}")
        return int.from_bytes(denib(_unwrap(self.t.xfer(call_frame(addr, r0, r1, r2, r3)), C_CALL)), "big")

    def dma_stage(self, src):
        """DMA-stage 64 bytes from `src` (gated ON-DEVICE to the mask ROM
        0x01200000..0x01203FC0) into SDRAM scratch, return (status, 64 bytes).
        status 1 = DMA done, 0 = timeout."""
        payload = denib(_unwrap(self.t.xfer(dma_frame(src)), C_DMA))
        if len(payload) != 65:
            raise MonitorError(f"DMA reply has {len(payload)} bytes, expected 65")
        return payload[0], payload[1:]

    def dma_dump(self, lo=0x01200000, hi=0x01204000, progress=None):
        """Step-B: dump [lo,hi) of the mask ROM via 64-byte DMA stages. Returns bytes."""
        out = bytearray()
        for src in range(lo, hi, 64):
            status, chunk = self.dma_stage(src)
            if status != 1:
                raise MonitorError(f"DMA timeout at 0x{src:08x}")
            out += chunk
            if progress:
                progress(src, len(out))
        return bytes(out)


# ---- self-test against the mock device ----
def _selftest():
    dev = MockDevice()
    m = Tr8sMonitor(dev)
    fails = []
    def ck(name, cond, d=""):
        print(f"  {'ok  ' if cond else 'FAIL'}  {name}" + (f"   {d}" if d else ""))
        if not cond: fails.append(name)

    ck("ping returns a 0x7D/0x00 marker", m.ping()[:3] == bytes([0xF0, 0x7D, 0x00]))
    # poke then peek-back (SDRAM)
    blk = bytes(range(16))
    ck("poke SDRAM returns count", m.poke(0x60810000, blk) == 16)
    ck("peek-back equals written", m.peek(0x60810000, 16) == blk)
    # SRAM write/read
    ck("poke SRAM ok", m.poke(0x20000000, b"\x01\x02\x03\x04") == 4)
    ck("peek SRAM ok", m.peek(0x20000000, 4) == b"\x01\x02\x03\x04")
    # TCM read ok, TCM write refused by device (NAK)
    try: m.poke(0x01000000, b"\x00"); ck("poke TCM -> NAK", False)
    except MonitorNak: ck("poke TCM -> NAK", True)
    ck("peek TCM ok", m.peek(0x01000000, 8) == bytes(8))
    # host-side guardrail: register space refused before send
    try: m.peek(0x40000000, 4); ck("peek register -> GuardrailError", False)
    except GuardrailError: ck("peek register -> GuardrailError", True)
    try: m.poke(0x40000000, b"\x00"); ck("poke register -> GuardrailError", False)
    except GuardrailError: ck("poke register -> GuardrailError", True)
    try: m.call(0xE0000000); ck("call system -> GuardrailError", False)
    except GuardrailError: ck("call system -> GuardrailError", True)
    # length caps
    try: m.peek(0x60000000, 0x81); ck("peek cap enforced host-side", False)
    except MonitorError: ck("peek cap enforced host-side", True)
    # call allowed region (mock echoes low word of addr)
    ck("call SDRAM returns a value", m.call(0x60860000) == 0x60860000)
    try: m.call(0x20000000); ck("call SRAM -> device NAK", False)
    except MonitorNak: ck("call SRAM -> device NAK", True)
    # frame encodings match the proven device framing
    ck("peek_frame bytes", peek_frame(0x60810000, 16).hex() == "f0411000000045127d01000006000801000000000000010072f7")
    ck("nib/denib roundtrip", denib(nib(bytes(range(256)))) == bytes(range(256)))
    print("\n" + ("PASS" if not fails else f"FAIL ({len(fails)}): {fails}"))
    return 0 if not fails else 1


def _cli(argv):
    """Live commands over USB-MIDI. No args -> mock self-test."""
    if not argv:
        return _selftest()
    cmd = argv[0]
    if cmd in ("-h", "--help", "help"):
        print("usage: tr8s_monitor.py [ping | peek <addr> <n> | poke <addr> <hex> | "
              "call <addr> [r0 r1 r2 r3]]   (no args = mock self-test)\n"
              "\n"
              "Only ONE session may drive the unit at a time; others wait their turn and\n"
              "report who holds it. Env: TR8S_MONITOR_LOCK=<path> (lockfile, machine-global),\n"
              "TR8S_LOCK_TIMEOUT=<sec|inf> (cap the wait; default 60s, 'inf'=forever),\n"
              "TR8S_LOCK_FORCE=1 (bypass).")
        return 0
    port = None
    rest = argv[1:]
    if rest and rest[0] == "--port":
        port = rest[1]; rest = rest[2:]
    m = Tr8sMonitor(MidoTransport(port_name=port))
    if cmd == "ping":
        r = m.ping()
        print("ping reply:", r.hex(),
              f"(MON_VER 0x{((r[2]<<4|r[3])<<8)|(r[4]<<4|r[5]):04x})" if len(r) >= 6 else "")
        return 0
    if cmd == "peek":
        addr = int(rest[0], 0); n = int(rest[1], 0)
        data = m.peek(addr, n)
        print(f"peek 0x{addr:08x} [{n}]: {data.hex()}")
        return 0
    if cmd == "poke":
        addr = int(rest[0], 0); data = bytes.fromhex(rest[1])
        print(f"poke 0x{addr:08x} [{len(data)}]: wrote {m.poke(addr, data)} bytes")
        return 0
    if cmd == "dma":
        src = int(rest[0], 0) if rest else 0x01200000
        status, data = m.dma_stage(src)
        print(f"dma_stage 0x{src:08x}: status={status} ({'ok' if status == 1 else 'TIMEOUT'})")
        print(f"  first word: {data[:4].hex()}  (mask ROM reachable if 00000601 = 0x01060000)")
        print(f"  64 bytes:   {data.hex()}")
        return 0
    if cmd == "dmadump":
        import hashlib
        out = rest[0] if rest else "bootrom_full_16k.bin"
        data = m.dma_dump(progress=lambda s, n: print(f"\r  0x{s:08x}  {n}/16384", end="", flush=True))
        print()
        with open(out, "wb") as f:
            f.write(data)
        print(f"dumped {len(data)} bytes -> {out}  sha256 {hashlib.sha256(data).hexdigest()}")
        return 0
    if cmd == "call":
        addr = int(rest[0], 0)
        regs = [int(x, 0) for x in rest[1:5]] + [0, 0, 0, 0]
        ret = m.call(addr, *regs[:4])
        print(f"call 0x{addr:08x}(r0=0x{regs[0]:x}..): ret=0x{ret:08x}")
        return 0
    print(f"unknown command: {cmd}"); return 2


if __name__ == "__main__":
    import os
    rc = 0
    try:
        rc = _cli(sys.argv[1:])
    except MonitorDead as e:
        print(f"HUNG: {e}", file=sys.stderr); rc = 3
    except (MonitorError, GuardrailError) as e:
        print(f"ERROR: {e}", file=sys.stderr); rc = 1
    # Flush, then hard-exit: closing the rtmidi ports hangs at interpreter
    # shutdown on macOS, and stdout is block-buffered when piped to a file.
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(rc)
