#!/usr/bin/env python3
"""usbdiag_host.py -- standalone host client for the 100%-own usbdiag firmware.

Clean-room host tool. Uses the bare usbdiag SysEx envelope:

    F0 7D <cmd> <payload...> F7      request / reply
    F0 7D 7E F7                      NAK (refused or malformed request)

The firmware also accepts the legacy DT1-wrapped envelope used by
src/cfw/host/tr8s_monitor.py, but this client always sends the bare form.
Replies keep the monitor's nibble encoding for binary payloads: each byte is
two 7-bit-safe bytes (hi nibble, lo nibble).

Commands (protocol version 0x0503):
    0x00 PING     no payload -> F0 7D <ver:4 nibbles> F7
    0x01 PEEK     nib(addr:4 BE) nib(len:2 BE) -> F0 7D 01 nib(data) F7
    0x02 POKE     nib(addr:4 BE) nib(data) -> F0 7D 02 nib(count:2 BE) F7
    0x03 CALL     nib(addr:4)+4x nib(arg:4) -> F0 7D 03 nib(ret:4) F7
    0x04 DMA      nib(src:4 BE) -> F0 7D 04 nib(status:1) nib(64 B) F7
                  (legacy fixed 64-byte mask-ROM DMA reply)
    0x05 STATUS   no payload -> F0 7D 05 nib(16-byte status record) F7
    0x06 LCD      row(1 byte: 0|1) + <=16 printable ASCII -> F0 7D 06 row F7
    0x07 REATTACH no payload -> F0 7D 07 F7, then D+ detach/re-attach
    0x08 DMA2     nib(src:4 BE) nib(len:2 BE) -> F0 7D 08 nib(status,len) nib(data) F7
    0x0A LCDRAW   nib((rs,byte)* pairs) (rs 0=cmd 1=data, <=32 pairs) -> F0 7D 0A count F7
    0x0B CPUINFO  no payload -> F0 7D 0B nib(16 u32 BE CPU state) F7
    0x0C SPIFLASH nib(off:4) nib(len:2) -> nib(status:1) nib(data) F7 (boot SPI flash, read-only)
    0x0D NOR      nib(off:4) nib(len:2) -> nib(status:1) nib(data) F7 (external NOR, read-only)
    0x0E SUBCPU   nib(off:4) nib(len:2) -> nib(status:1) nib(data) F7 (panel flash, read-only)
    0x0F PANEL    subcmd(1: start/stop/drain/clear/status) -> nib(status:1) nib(count:2) nib(data) F7
                  (passive channel-4 panel RX listener; no reset/TX, RAM buffer)

Usage:
    usbdiag_host.py [--port <substr>] [--timeout <sec>] <command> [args]
    usbdiag_host.py ports
    usbdiag_host.py selftest
    python3 -I src/cfw/host/usbdiag_host.py ping
    python3 -I src/cfw/host/usbdiag_host.py status
    python3 -I src/cfw/host/usbdiag_host.py peek 0x60000000 16
    python3 -I src/cfw/host/usbdiag_host.py dump 0x60000000 64
    python3 -I src/cfw/host/usbdiag_host.py poke 0x60010000 deadbeef
    python3 -I src/cfw/host/usbdiag_host.py call 0x60010000 1 2 3 4
    python3 -I src/cfw/host/usbdiag_host.py run 0x60010000 47700020 1 2
    python3 -I src/cfw/host/usbdiag_host.py lcdcmd 01
    python3 -I src/cfw/host/usbdiag_host.py lcddata 48656c6c6f
    python3 -I src/cfw/host/usbdiag_host.py cpuinfo
    python3 -I src/cfw/host/usbdiag_host.py dma 0x01200000 64
    python3 -I src/cfw/host/usbdiag_host.py dmadump 0x01200000 0x01204000 out.bin
    python3 -I src/cfw/host/usbdiag_host.py lcd 1 "hello usbdiag"
    python3 -I src/cfw/host/usbdiag_host.py reattach
    python3 -I src/cfw/host/usbdiag_host.py spiflash 0x0 96
    python3 -I src/cfw/host/usbdiag_host.py spiflashdump 0x0 0x60000 boot_sector0.bin
    python3 -I src/cfw/host/usbdiag_host.py nor 0x0 64
    python3 -I src/cfw/host/usbdiag_host.py nordump 0x0 0x4000000 nor.bin
    python3 -I src/cfw/host/usbdiag_host.py subcpu 0x0 64
    python3 -I src/cfw/host/usbdiag_host.py subcpudump 0x0 0x10000 subcpu_flash.bin
    python3 -I src/cfw/host/usbdiag_host.py panel start
    python3 -I src/cfw/host/usbdiag_host.py panel drain
    python3 -I src/cfw/host/usbdiag_host.py memdump 0x01100000 0x01180000 core1.bin

SAFETY: default usbdiag builds are RAM-only: MMIO POKE and CALL/run are
disabled on the device (NAK) unless the firmware was compiled with
USBDIAG_ENABLE_UNSAFE=1. That unsafe build exposes MMIO writes (boot SPI
flash/SDHI controllers) and arbitrary uploaded Thumb code, which can erase
persistent storage. See src/cfw/features/usbdiag/README.md.

Only one process at a time may drive the unit; this tool shares the machine-
global lock used by tr8s_monitor.py (~/.cache/tr8s/monitor.lock). Env overrides:
TR8S_MONITOR_LOCK, TR8S_LOCK_TIMEOUT (<sec|inf>), TR8S_LOCK_FORCE=1.
"""

import hashlib
import os
import sys
import time

SYSEX_ID = 0x7D
NAK = bytes([0xF0, SYSEX_ID, 0x7E, 0xF7])

C_PING = 0x00
C_PEEK = 0x01
C_POKE = 0x02
C_CALL = 0x03
C_DMA = 0x04
C_STATUS = 0x05
C_LCD = 0x06
C_REATTACH = 0x07
C_DMA2 = 0x08
C_LCDRAW = 0x0A
C_CPUINFO = 0x0B
C_SPIFLASH = 0x0C
C_NOR = 0x0D
C_SUBCPU = 0x0E
C_PANEL = 0x0F

PEEK_CAP = 0x80
POKE_CAP = 0x40
DMA_WINDOW = 64
DMA_ROM_BASE = 0x01200000
DMA_ROM_END = 0x01204000
DUMP_CAP = 0x80
SPIFLASH_SIZE = 0x01000000
NOR_SIZE = 0x04000000
SUBCPU_SIZE = 0x00100000
PANEL_CAP = 0x80
PANEL_SUB = {"start": 0, "stop": 1, "drain": 2, "clear": 3, "status": 4}

# Decoded runtime panel control IDs (TR-8S v3.00; see
# docs/analysis/internals/panel-input-map.md). The same numeric ID may exist
# in different frame classes (e.g. TR-REC button 0x32 and SHUFFLE pot 0x32).
PANEL_ENCODERS = {0x00: "VALUE", 0x01: "TEMPO"}
PANEL_BUTTONS = {
    **{0x00 + i: f"STEP {i + 1}" for i in range(16)},
    **{0x10 + i: f"PATTERN {chr(ord('A') + i)}" for i in range(8)},
    0x18: "BD", 0x19: "SD", 0x1A: "LT", 0x1B: "MT", 0x1C: "HT",
    0x1D: "RS", 0x1E: "HC", 0x1F: "CH", 0x20: "OH", 0x21: "CC", 0x22: "RC",
    0x23: "ACCENT STEP", 0x24: "START/STOP", 0x25: "MUTE",
    0x26: "MANUAL TRIG", 0x27: "AUTO FILL ON", 0x28: "MASTER FX ON",
    0x29: "UTILITY", 0x2A: "COPY", 0x2B: "CTRL SELECT", 0x2C: "SAMPLE",
    0x2D: "INST", 0x2E: "KIT", 0x2F: "ENTER", 0x30: "WRITE",
    0x31: "PTN SELECT", 0x32: "TR-REC", 0x33: "MOTION REC",
    0x34: "MOTION ON", 0x35: "SUB", 0x36: "LAST", 0x37: "INST PLAY",
    0x38: "INST REC",
}
PANEL_GPIO_KEYS = {0x39: "SHIFT", 0x3A: "CLEAR", 0x3B: "POWER_OFF"}
PANEL_ABSOLUTE = {
    0x00: "BD LEVEL", 0x01: "BD CTRL", 0x02: "BD DECAY", 0x05: "BD TUNE",
    0x03: "SD LEVEL", 0x0C: "SD CTRL", 0x0E: "SD DECAY", 0x0F: "SD TUNE",
    0x09: "LT LEVEL", 0x0D: "LT CTRL", 0x0A: "LT DECAY", 0x0B: "LT TUNE",
    0x08: "MT LEVEL", 0x11: "MT CTRL", 0x12: "MT DECAY", 0x15: "MT TUNE",
    0x10: "HT LEVEL", 0x1D: "HT CTRL", 0x1F: "HT DECAY", 0x1E: "HT TUNE",
    0x13: "RS LEVEL", 0x1A: "RS CTRL", 0x1B: "RS DECAY", 0x2E: "RS TUNE",
    0x19: "HC LEVEL", 0x2A: "HC CTRL", 0x2D: "HC DECAY", 0x2F: "HC TUNE",
    0x18: "CH LEVEL", 0x29: "CH CTRL", 0x28: "CH DECAY", 0x2B: "CH TUNE",
    0x21: "OH LEVEL", 0x27: "OH CTRL", 0x26: "OH DECAY", 0x24: "OH TUNE",
    0x20: "CC LEVEL", 0x23: "CC CTRL", 0x25: "CC DECAY", 0x22: "CC TUNE",
    0x35: "RC LEVEL", 0x31: "RC CTRL", 0x30: "RC DECAY", 0x33: "RC TUNE",
    0x04: "ACCENT LEVEL", 0x06: "EXT IN", 0x07: "VOLUME",
    0x14: "DELAY LEVEL", 0x16: "DELAY FEEDBACK", 0x17: "REVERB",
    0x1C: "DELAY TIME", 0x2C: "MASTER FX CTRL", 0x32: "SHUFFLE",
    0x34: "AUTO FILL IN",
}

# Readable/writable gates mirrored from the firmware (host defense in depth).
READABLE = (
    (0x60000000, 0x61000000),
    (0x40000000, 0x40060000),
    (0x01000000, 0x01050000),
    (0x20000000, 0x200C0000),
    (0x01100000, 0x01180000),
    (0x41000000, 0x42000000),
)
WRITABLE = (
    (0x60010000, 0x61000000),   # SDRAM above the running image
    (0x40000000, 0x40060000),   # MMIO aperture
    (0x20000000, 0x200C0000),   # SRAM
)
# Register/device space is never touched blind; explicit --force is required.
FORBIDDEN = ((0x40000000, 0x50000000), (0xE0000000, 0xE0010000))


class DiagError(Exception):
    """Transport/protocol error."""


class DiagNak(DiagError):
    """Device refused the request (safety gate or malformed request)."""


class GuardrailError(DiagError):
    """Host refused a request before sending it."""


def nib(bs):
    out = bytearray()
    for b in bs:
        out += bytes((b >> 4, b & 0x0F))
    return bytes(out)


def denib(bs):
    if len(bs) % 2:
        raise DiagError("odd nibble count")
    out = bytearray()
    for i in range(0, len(bs), 2):
        hi, lo = bs[i], bs[i + 1]
        if hi >= 0x10 or lo >= 0x10:
            raise DiagError("bad nibble byte in device reply")
        out.append((hi << 4) | lo)
    return bytes(out)


def decode_panel_events(data):
    """Decode raw channel-4 panel bytes into (kind, name, value, raw) tuples."""
    data = bytes(data)
    events = []
    i = 0
    n = len(data)
    while i < n:
        b = data[i]
        if b in (0xFC, 0xFE):
            events.append(("heartbeat", "FC/FE", b, data[i:i + 1]))
            i += 1
        elif b == 0x80 and i + 2 < n:
            cid, state = data[i + 1], data[i + 2]
            events.append(("button", PANEL_BUTTONS.get(cid, f"button_0x{cid:02x}"),
                           state, data[i:i + 3]))
            i += 3
        elif b == 0x92 and i + 2 < n:
            eid, delta = data[i + 1], data[i + 2] - 0x40
            events.append(("encoder", PANEL_ENCODERS.get(eid, f"encoder_0x{eid:02x}"),
                           delta, data[i:i + 3]))
            i += 3
        elif b in (0x90, 0x91) and i + 2 < n:
            cid = data[i + 1]
            value = data[i + 2] + (0x80 if b == 0x91 else 0)
            events.append(("absolute", PANEL_ABSOLUTE.get(cid, f"abs_0x{cid:02x}"),
                           value, data[i:i + 3]))
            i += 3
        elif b in (0xA0, 0xA1, 0xA2, 0xA3) and i + 2 < n:
            group = 0 if b in (0xA0, 0xA1) else 1
            value = data[i + 2] + (0x80 if (b & 1) else 0)
            name = "pressure-pad contact/gate" if group == 0 else "pressure-pad pressure"
            events.append(("pressure-pad", name, value, data[i:i + 3]))
            i += 3
        else:
            events.append(("unknown", None, b, data[i:i + 1]))
            i += 1
    return events


def _in(region, addr, n):
    lo, hi = region
    return lo <= addr and addr + max(n, 1) <= hi


def _forbidden(addr, n):
    for lo, hi in FORBIDDEN:
        if addr < hi and addr + max(n, 1) > lo:
            return True
    return False


def _readable(addr, n):
    return any(_in(r, addr, n) for r in READABLE)


def _writable(addr, n):
    return any(_in(r, addr, n) for r in WRITABLE)


# ---- bare frame builders ----
def _frame(cmd, payload=b""):
    return bytes([0xF0, SYSEX_ID, cmd]) + bytes(payload) + bytes([0xF7])


def ping_frame():
    return _frame(C_PING)


def peek_frame(addr, n):
    return _frame(C_PEEK, nib(addr.to_bytes(4, "big")) + nib(n.to_bytes(2, "big")))


def poke_frame(addr, data):
    return _frame(C_POKE, nib(addr.to_bytes(4, "big")) + nib(bytes(data)))


def dma_frame(src):
    return _frame(C_DMA, nib(src.to_bytes(4, "big")))


def status_frame():
    return _frame(C_STATUS)


def lcd_frame(row, text):
    return _frame(C_LCD, bytes([row]) + bytes(text))


def reattach_frame():
    return _frame(C_REATTACH)


def dma2_frame(src, n):
    return _frame(C_DMA2, nib(src.to_bytes(4, "big")) + nib(n.to_bytes(2, "big")))


def call_frame(addr, r0=0, r1=0, r2=0, r3=0):
    payload = nib(addr.to_bytes(4, "big"))
    for r in (r0, r1, r2, r3):
        payload += nib((r & 0xFFFFFFFF).to_bytes(4, "big"))
    return _frame(C_CALL, payload)


def lcdraw_frame(pairs):
    raw = bytearray()
    for rs, b in pairs:
        raw.append(rs & 1)
        raw.append(b & 0xFF)
    return _frame(C_LCDRAW, nib(raw))


def cpuinfo_frame():
    return _frame(C_CPUINFO)


def dump_read_frame(cmd, offset, n):
    return _frame(cmd, nib((offset & 0xFFFFFFFF).to_bytes(4, "big"))
                  + nib((n & 0xFFFF).to_bytes(2, "big")))


def panel_frame(subcmd):
    return _frame(C_PANEL, bytes([subcmd]))


# ---- machine-global hardware lock (shared with tr8s_monitor.py) ----
class HardwareLock:
    """Exclusive machine-global advisory lock serialising access to the unit."""

    def __init__(self, label=""):
        self.label = label or " ".join(sys.argv[1:]) or "(session)"
        self.fd = None

    def acquire(self):
        if os.environ.get("TR8S_LOCK_FORCE") == "1":
            return self
        env = os.environ.get("TR8S_LOCK_TIMEOUT")
        if env in (None, ""):
            timeout = 60.0
        elif env in ("inf", "none"):
            timeout = None
        else:
            timeout = float(env)
        path = os.environ.get("TR8S_MONITOR_LOCK") or os.path.expanduser(
            "~/.cache/tr8s/monitor.lock")
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        import errno
        import fcntl
        self.fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        start = time.time()
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                    os.close(self.fd)
                    self.fd = None
                    raise
                if timeout is not None and time.time() - start > timeout:
                    os.close(self.fd)
                    self.fd = None
                    raise DiagError(f"unit busy after {timeout:.0f}s "
                                    f"({path} held by another process)")
                time.sleep(0.05)
        try:
            os.ftruncate(self.fd, 0)
            os.lseek(self.fd, 0, 0)
            os.write(self.fd, (f"pid={os.getpid()} "
                               f"since={time.strftime('%Y-%m-%d %H:%M:%S')} "
                               f"cmd={self.label}").encode()[:200])
            os.fsync(self.fd)
        except OSError:
            pass
        return self

    def release(self):
        if self.fd is not None:
            import fcntl
            try:
                os.ftruncate(self.fd, 0)
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                os.close(self.fd)
                self.fd = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *a):
        self.release()


# ---- transports ----
class Transport:
    def xfer(self, frame: bytes) -> bytes:
        raise NotImplementedError


class MidoTransport(Transport):
    """Live USB-MIDI transport using mido/rtmidi."""

    def __init__(self, port=None, timeout=1.0, lock=True):
        self.lock = HardwareLock().acquire() if lock else None
        try:
            import mido
            self.mido = mido
            self.timeout = timeout
            outs = mido.get_output_names()
            ins = mido.get_input_names()
            needle = (port or "usbdiag").lower()
            out_name = next((n for n in outs if needle in n.lower()), None)
            in_names = [n for n in ins if needle in n.lower()]
            if out_name is None or not in_names:
                raise DiagError(
                    f"no USB-MIDI port matching {needle!r}; "
                    f"outputs={outs} inputs={ins}")
            self.out = mido.open_output(out_name)
            self.inp = mido.open_input(in_names[0])
            self._drain(settle=0.15)
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.lock is not None:
            self.lock.release()
            self.lock = None

    def _drain(self, settle=0.0):
        if settle:
            time.sleep(settle)
        for _ in self.inp.iter_pending():
            pass

    def xfer(self, frame, timeout=None):
        if self.lock is not None and self.lock.fd is None:
            self.lock.acquire()
        self._drain()
        self.out.send(self.mido.Message("sysex", data=list(frame[1:-1])))
        expected = frame[2] if frame[:2] == bytes([0xF0, SYSEX_ID]) else None
        deadline = time.time() + (timeout if timeout is not None else self.timeout)
        while time.time() < deadline:
            for msg in self.inp.iter_pending():
                if msg.type != "sysex":
                    continue
                reply = bytes([0xF0]) + bytes(msg.data) + bytes([0xF7])
                if reply == NAK:
                    raise DiagNak()
                if expected is None or (len(reply) >= 3 and reply[2] == expected):
                    return reply
            time.sleep(0.002)
        raise DiagError("timeout waiting for device reply")


class MockDevice(Transport):
    """In-process protocol mock for selftest / offline frame checks."""

    def __init__(self):
        self.version = 0x0500
        self.mem = {}
        self.rom = bytes(((i * 37 + 11) & 0xFF) for i in range(DMA_ROM_END - DMA_ROM_BASE))
        self.lcd_rows = [bytearray(b" " * 16), bytearray(b" " * 16)]
        self.last_dma_status = 0
        self.last_dma_addr = 0
        self.last_dma_len = 0
        self.rx_frames = 0
        self.tx_frames = 0
        self.reattach_count = 0
        self.configured = True
        self.high_speed = True
        self.panel_capturing = False
        self.panel_link_up = False
        self.panel_buf = bytearray()

    def _reply(self, cmd, payload=b""):
        self.tx_frames += 1
        return _frame(cmd, payload)

    def xfer(self, frame):
        if len(frame) < 4 or frame[0] != 0xF0 or frame[-1] != 0xF7 or frame[1] != SYSEX_ID:
            return NAK
        cmd = frame[2]
        p = frame[3:-1]
        self.rx_frames += 1
        if cmd == C_PING:
            if p:
                return NAK
            v = self.version
            return bytes([0xF0, SYSEX_ID,
                          (v >> 12) & 0xF, (v >> 8) & 0xF,
                          (v >> 4) & 0xF, v & 0xF, 0xF7])
        if cmd == C_STATUS:
            if p:
                return NAK
            f = bytearray(16)
            f[0] = (self.version >> 8) & 0xFF
            f[1] = self.version & 0xFF
            f[2] = (1 if self.configured else 0) | (2 if self.high_speed else 0)
            f[3] = self.last_dma_status
            f[4:8] = self.last_dma_addr.to_bytes(4, "big")
            f[8:10] = self.last_dma_len.to_bytes(2, "big")
            f[10:12] = self.rx_frames.to_bytes(2, "big")
            f[12:14] = self.tx_frames.to_bytes(2, "big")
            f[14:16] = self.reattach_count.to_bytes(2, "big")
            return self._reply(C_STATUS, nib(f))
        if cmd == C_PEEK:
            if len(p) != 12:
                return NAK
            try:
                addr = int.from_bytes(denib(p[:8]), "big")
                n = int.from_bytes(denib(p[8:12]), "big")
            except DiagError:
                return NAK
            if n > PEEK_CAP or not _readable(addr, n):
                return NAK
            data = bytes(self.mem.get(addr + i, 0) for i in range(n))
            return self._reply(C_PEEK, nib(data))
        if cmd == C_POKE:
            if len(p) < 10 or (len(p) - 8) % 2:
                return NAK
            try:
                addr = int.from_bytes(denib(p[:8]), "big")
                data = denib(p[8:])
            except DiagError:
                return NAK
            if len(data) > POKE_CAP or not _writable(addr, len(data)):
                return NAK
            for i, b in enumerate(data):
                self.mem[addr + i] = b
            return self._reply(C_POKE, nib(len(data).to_bytes(2, "big")))
        if cmd in (C_DMA, C_DMA2):
            if cmd == C_DMA:
                if len(p) != 8:
                    return NAK
                try:
                    addr = int.from_bytes(denib(p[:8]), "big")
                except DiagError:
                    return NAK
                n = 64
            else:
                if len(p) != 12:
                    return NAK
                try:
                    addr = int.from_bytes(denib(p[:8]), "big")
                    n = int.from_bytes(denib(p[8:12]), "big")
                except DiagError:
                    return NAK
                if not (1 <= n <= DMA_WINDOW):
                    return NAK
            if (addr < DMA_ROM_BASE or addr > DMA_ROM_END - DMA_WINDOW
                    or addr & 3):
                return NAK
            self.last_dma_status = 1
            self.last_dma_addr = addr
            self.last_dma_len = n
            off = addr - DMA_ROM_BASE
            data = self.rom[off:off + n]
            if cmd == C_DMA:
                return self._reply(C_DMA, nib(bytes([1]) + self.rom[off:off + 64]))
            return self._reply(C_DMA2, nib(bytes([1, n]) + data))
        if cmd == C_CALL:
            if len(p) != 40:
                return NAK
            try:
                addr = int.from_bytes(denib(p[:8]), "big")
            except DiagError:
                return NAK
            if not ((0x60010000 <= addr < 0x61000000) or (0x20000000 <= addr < 0x200C0000)):
                return NAK
            # deterministic mock return: low word of addr + first arg
            try:
                a0 = int.from_bytes(denib(p[8:16]), "big")
            except DiagError:
                return NAK
            ret = ((addr & 0xFFFFFFFF) ^ (a0 & 0xFFFFFFFF)) & 0xFFFFFFFF
            return self._reply(C_CALL, nib(ret.to_bytes(4, "big")))
        if cmd == C_LCDRAW:
            if len(p) < 4 or len(p) > 128 or len(p) % 4:
                return NAK
            try:
                raw = denib(p)
            except DiagError:
                return NAK
            for i in range(0, len(raw), 2):
                if raw[i] > 1:
                    return NAK
            return self._reply(C_LCDRAW, bytes([len(raw) // 2]))
        if cmd == C_CPUINFO:
            if p:
                return NAK
            self.cpuinfo = [0x410FC270, 0, 0, 0, 0, 0, 0, 0,
                            0, 0, 0, 0, 0x01050800, 0, 0, 0]
            data = b"".join(w.to_bytes(4, "big") for w in self.cpuinfo)
            return self._reply(C_CPUINFO, nib(data))
        if cmd in (C_SPIFLASH, C_NOR, C_SUBCPU):
            if len(p) != 12:
                return NAK
            try:
                off = int.from_bytes(denib(p[:8]), "big")
                n = int.from_bytes(denib(p[8:12]), "big")
            except DiagError:
                return NAK
            limit = {C_SPIFLASH: SPIFLASH_SIZE, C_NOR: NOR_SIZE,
                     C_SUBCPU: SUBCPU_SIZE}[cmd]
            if not (1 <= n <= DUMP_CAP) or off > limit - n:
                return NAK
            if cmd == C_SPIFLASH:
                data = bytes(((off + i) * 13 + 7) & 0xFF for i in range(n))
            elif cmd == C_NOR:
                data = bytes(((off + i) * 29 + 3) & 0xFF for i in range(n))
            else:
                data = bytes(((off + i) * 7 + 0x79) & 0xFF for i in range(n))
            return self._reply(cmd, nib(b"\x00" + data))
        if cmd == C_LCD:
            if not (1 <= len(p) <= 17):
                return NAK
            row = p[0]
            text = p[1:]
            if row > 1 or len(text) > 16 or any(c < 0x20 or c > 0x7E for c in text):
                return NAK
            pad = 16 - len(text)
            left = pad // 2
            self.lcd_rows[row] = bytearray(b" " * left + bytes(text) + b" " * (pad - left))
            return self._reply(C_LCD, bytes([row]))
        if cmd == C_REATTACH:
            if p:
                return NAK
            self.reattach_count += 1
            return self._reply(C_REATTACH)
        if cmd == C_PANEL:
            if len(p) != 1 or p[0] not in (0, 1, 2, 3, 4):
                return NAK
            sub = p[0]
            if sub == 0:
                self.panel_link_up = True
                self.panel_capturing = True
                self.panel_buf = bytearray(b"\xb0\x00\x2a\x00")
            elif sub == 1:
                self.panel_capturing = False
            elif sub == 2:
                pass  # drain: copy below then clear
            elif sub == 3:
                self.panel_buf.clear()
            elif sub == 4:
                pass
            data = bytes(self.panel_buf) if sub in (2, 4) else b""
            if sub == 2:
                self.panel_buf.clear()
            status = ((1 if self.panel_capturing else 0) |
                      (4 if self.panel_link_up else 0))
            return self._reply(C_PANEL, nib(bytes([status])
                                            + len(data).to_bytes(2, "big")
                                            + data))
        return NAK


# ---- client ----
class UsbDiag:
    def __init__(self, transport: Transport):
        self.t = transport

    @staticmethod
    def _unwrap(reply, cmd):
        if reply == NAK:
            raise DiagNak()
        if len(reply) < 4 or reply[0] != 0xF0 or reply[1] != SYSEX_ID or reply[-1] != 0xF7:
            raise DiagError(f"malformed reply {reply.hex()}")
        if reply[2] != cmd:
            raise DiagError(f"reply cmd 0x{reply[2]:02x} != expected 0x{cmd:02x}")
        return reply[3:-1]

    def ping(self):
        r = self.t.xfer(ping_frame())
        if r == NAK:
            raise DiagNak()
        if len(r) == 7 and r[0] == 0xF0 and r[1] == SYSEX_ID and r[6] == 0xF7:
            ver = 0
            for b in r[2:6]:
                if b >= 0x10:
                    raise DiagError(f"bad ping reply {r.hex()}")
                ver = (ver << 4) | b
            return ver
        raise DiagError(f"bad ping reply {r.hex()}")

    def status(self):
        f = denib(self._unwrap(self.t.xfer(status_frame()), C_STATUS))
        if len(f) != 16:
            raise DiagError(f"status record is {len(f)} bytes, expected 16")
        flags = f[2]
        return {
            "version": (f[0] << 8) | f[1],
            "configured": bool(flags & 1),
            "high_speed": bool(flags & 2),
            "last_dma_status": f[3],
            "last_dma_addr": int.from_bytes(f[4:8], "big"),
            "last_dma_len": int.from_bytes(f[8:10], "big"),
            "rx_frames": int.from_bytes(f[10:12], "big"),
            "tx_frames": int.from_bytes(f[12:14], "big"),
            "reattach_count": int.from_bytes(f[14:16], "big"),
        }

    def peek(self, addr, n=16, force=False):
        if n < 0 or n > PEEK_CAP:
            raise DiagError(f"peek len {n} > cap {PEEK_CAP}")
        if not _readable(addr, n):
            raise GuardrailError(f"refusing PEEK outside allowed memory regions at 0x{addr:08x} [{n}]")
        if not force and _forbidden(addr, n):
            raise GuardrailError(
                f"refusing PEEK into register/device space 0x{addr:08x} "
                f"(pass --force for a deliberate aperture read)")
        return denib(self._unwrap(self.t.xfer(peek_frame(addr, n)), C_PEEK))

    def dump(self, addr, n, force=False):
        if n < 0:
            raise DiagError("negative dump length")
        if n and not _readable(addr, n):
            raise GuardrailError(f"refusing dump outside allowed memory regions at 0x{addr:08x} [{n}]")
        if n and not force and _forbidden(addr, n):
            raise GuardrailError(f"refusing dump into register/device space 0x{addr:08x} (pass --force)")
        out = bytearray()
        off = 0
        while off < n:
            chunk = min(PEEK_CAP, n - off)
            out += self.peek(addr + off, chunk, force=force)
            off += chunk
        return bytes(out)

    def poke(self, addr, data, force=False):
        data = bytes(data)
        if len(data) == 0:
            raise DiagError("poke needs at least one byte")
        if len(data) > POKE_CAP:
            raise DiagError(f"poke len {len(data)} > cap {POKE_CAP}")
        if not _writable(addr, len(data)):
            raise GuardrailError(
                f"refusing POKE at 0x{addr:08x} [{len(data)}]: outside writable "
                f"SRAM/MMIO/SDRAM-above-image regions")
        if not force and _forbidden(addr, len(data)):
            raise GuardrailError(
                f"refusing POKE into register/device space 0x{addr:08x} "
                f"(pass --force for a deliberate aperture write)")
        p = denib(self._unwrap(self.t.xfer(poke_frame(addr, data)), C_POKE))
        if len(p) != 2:
            raise DiagError(f"bad poke ACK {p.hex()}")
        return int.from_bytes(p, "big")

    def dma(self, src, n=64):
        """Read n bytes (1..64) from the mask boot ROM via DMAC1 (DMA2 command)."""
        if not (1 <= n <= DMA_WINDOW):
            raise DiagError(f"dma len {n} not in 1..{DMA_WINDOW}")
        p = denib(self._unwrap(self.t.xfer(dma2_frame(src, n)), C_DMA2))
        if len(p) != 2 + n:
            raise DiagError(f"dma reply has {len(p)} bytes, expected {2 + n}")
        status, got_n = p[0], p[1]
        if got_n != n:
            raise DiagError(f"dma reply length {got_n} != requested {n}")
        return status, p[2:]

    def dma_legacy_stage(self, src):
        """Send the legacy fixed 64-byte DMA command (compatible with 0.1)."""
        p = denib(self._unwrap(self.t.xfer(dma_frame(src)), C_DMA))
        if len(p) != 65:
            raise DiagError(f"legacy DMA reply has {len(p)} bytes, expected 65")
        return p[0], p[1:]

    def call(self, addr, r0=0, r1=0, r2=0, r3=0):
        if not ((0x60010000 <= addr < 0x61000000) or (0x20000000 <= addr < 0x200C0000)):
            raise GuardrailError(f"refusing CALL at 0x{addr:08x}: outside SDRAM scratch/SRAM")
        p = denib(self._unwrap(self.t.xfer(call_frame(addr, r0, r1, r2, r3)), C_CALL))
        if len(p) != 4:
            raise DiagError(f"bad call reply {p.hex()}")
        return int.from_bytes(p, "big")

    def run(self, addr, code, r0=0, r1=0, r2=0, r3=0):
        code = bytes(code)
        if not code:
            raise DiagError("run needs non-empty code")
        if not ((0x60010000 <= addr < 0x61000000) or (0x20000000 <= addr < 0x200C0000)):
            raise GuardrailError("run code address must be SDRAM scratch or SRAM")
        for off in range(0, len(code), POKE_CAP):
            chunk = code[off:off + POKE_CAP]
            self.poke(addr + off, chunk, force=True)
        return self.call(addr, r0, r1, r2, r3)

    def lcd_raw(self, pairs):
        pairs = list(pairs)
        if not (1 <= len(pairs) <= 32):
            raise DiagError("lcdraw takes 1..32 (rs, byte) pairs")
        for rs, b in pairs:
            if rs not in (0, 1):
                raise DiagError("lcdraw rs must be 0 (cmd) or 1 (data)")
        p = self._unwrap(self.t.xfer(lcdraw_frame(pairs)), C_LCDRAW)
        if len(p) != 1 or p[0] != len(pairs):
            raise DiagError(f"bad lcdraw ACK {p.hex()}")
        return p[0]

    def lcd_cmds(self, raw):
        raw = bytes(raw)
        for off in range(0, len(raw), 32):
            chunk = raw[off:off + 32]
            self.lcd_raw([(0, b) for b in chunk])
        return len(raw)

    def lcd_data(self, raw):
        raw = bytes(raw)
        for off in range(0, len(raw), 32):
            chunk = raw[off:off + 32]
            self.lcd_raw([(1, b) for b in chunk])
        return len(raw)

    def cpuinfo(self):
        p = denib(self._unwrap(self.t.xfer(cpuinfo_frame()), C_CPUINFO))
        if len(p) != 64:
            raise DiagError(f"cpuinfo reply is {len(p)} bytes, expected 64")
        words = [int.from_bytes(p[i:i + 4], "big") for i in range(0, 64, 4)]
        names = ["CPUID", "ICSR", "VTOR", "AIRCR", "SCR", "CCR", "SHCSR",
                 "CFSR", "HFSR", "DFSR", "MMFAR", "BFAR", "MSP", "PSP",
                 "CONTROL/PRIMASK/FAULTMASK/BASEPRI", "SYST_CSR"]
        return dict(zip(names, words))

    def dmadump(self, lo, hi):
        if lo >= hi:
            raise DiagError("empty dump range")
        if lo < DMA_ROM_BASE or hi > DMA_ROM_END:
            raise GuardrailError(
                f"DMA source must stay inside mask ROM "
                f"0x{DMA_ROM_BASE:08x}..0x{DMA_ROM_END:08x}")
        out = bytearray()
        start = lo & ~0x3F
        end = (hi + 0x3F) & ~0x3F
        for src in range(start, end, 64):
            status, chunk = self.dma(src, 64)
            if status != 1:
                raise DiagError(f"DMA timeout at 0x{src:08x}")
            a = max(lo, src)
            b = min(hi, src + 64)
            out += chunk[a - src:b - src]
        return bytes(out)

    def lcd(self, row, text):
        if row not in (0, 1):
            raise DiagError("lcd row must be 0 or 1")
        raw = text.encode("ascii")
        if len(raw) > 16:
            raise DiagError("lcd text longer than 16 characters")
        if any(c < 0x20 or c > 0x7E for c in raw):
            raise DiagError("lcd text must be printable ASCII")
        p = self._unwrap(self.t.xfer(lcd_frame(row, raw)), C_LCD)
        if p != bytes([row]):
            raise DiagError(f"bad lcd ACK {p.hex()}")
        return row

    def reattach(self):
        self._unwrap(self.t.xfer(reattach_frame()), C_REATTACH)

    def _dump_read(self, cmd, name, limit, offset, n):
        if not (1 <= n <= DUMP_CAP):
            raise DiagError(f"{name} len {n} not in 1..{DUMP_CAP}")
        if offset < 0 or offset > limit - n:
            raise GuardrailError(
                f"refusing {name} outside 0x0..0x{limit:x} at 0x{offset:x} [{n}]")
        p = denib(self._unwrap(self.t.xfer(dump_read_frame(cmd, offset, n)), cmd))
        if len(p) != 1 + n:
            raise DiagError(f"{name} reply has {len(p)} bytes, expected {1 + n}")
        if p[0] != 0:
            raise DiagError(f"{name} device status {p[0]} at 0x{offset:x}")
        return p[1:]

    def spiflash(self, offset, n=16):
        return self._dump_read(C_SPIFLASH, "spiflash", SPIFLASH_SIZE, offset, n)

    def nor(self, offset, n=16):
        return self._dump_read(C_NOR, "nor", NOR_SIZE, offset, n)

    def subcpu(self, offset, n=16):
        return self._dump_read(C_SUBCPU, "subcpu", SUBCPU_SIZE, offset, n)

    # Read-only dump loops (no write/erase path exists in this client).
    @staticmethod
    def _chunked_dump(reader, lo, hi):
        if lo >= hi:
            raise DiagError("empty dump range")
        out = bytearray()
        pos = lo
        while pos < hi:
            n = min(DUMP_CAP, hi - pos)
            out += reader(pos, n)
            pos += n
        return bytes(out)

    def spiflash_dump(self, lo, hi):
        if lo < 0 or hi > SPIFLASH_SIZE:
            raise GuardrailError(
                f"spiflash dump range outside 0..0x{SPIFLASH_SIZE:x}")
        return self._chunked_dump(self.spiflash, lo, hi)

    def nor_dump(self, lo, hi):
        if lo < 0 or hi > NOR_SIZE:
            raise GuardrailError(f"NOR dump range outside 0..0x{NOR_SIZE:x}")
        return self._chunked_dump(self.nor, lo, hi)

    def subcpu_dump(self, lo, hi):
        if lo < 0 or hi > SUBCPU_SIZE:
            raise GuardrailError(
                f"subcpu dump range outside 0..0x{SUBCPU_SIZE:x}")
        return self._chunked_dump(self.subcpu, lo, hi)

    def panel(self, subcmd):
        name = subcmd if isinstance(subcmd, str) else None
        if name is not None:
            if name not in PANEL_SUB:
                raise DiagError(f"unknown panel subcommand {name!r}")
            subcmd = PANEL_SUB[name]
        if not isinstance(subcmd, int) or not (0 <= subcmd <= 4):
            raise DiagError("panel subcommand must be start/stop/drain/clear/status")
        p = denib(self._unwrap(self.t.xfer(panel_frame(subcmd)), C_PANEL))
        if len(p) < 3:
            raise DiagError("short PANEL reply")
        status = p[0]
        count = int.from_bytes(p[1:3], "big")
        if count > PANEL_CAP or len(p) != 3 + count:
            raise DiagError(f"bad PANEL reply count {count} len {len(p)}")
        return status, p[3:]

    def memdump(self, lo, hi, force=False):
        if lo >= hi:
            raise DiagError("empty dump range")
        if hi - lo > 0x1000000:
            raise GuardrailError("memdump range larger than 16 MiB")
        return self.dump(lo, hi - lo, force=force)




def hexdump(data, base=0):
    lines = []
    for off in range(0, len(data), 16):
        chunk = data[off:off + 16]
        hexpart = " ".join(f"{b:02x}" for b in chunk)
        asciipart = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{base + off:08x}  {hexpart:<47}  |{asciipart}|")
    return "\n".join(lines)


def _selftest():
    fails = []

    def ck(name, cond, extra=""):
        print(f"  {'ok  ' if cond else 'FAIL'}  {name}" + (f"   {extra}" if extra else ""))
        if not cond:
            fails.append(name)

    ck("nib/denib roundtrip", denib(nib(bytes(range(256)))) == bytes(range(256)))
    ck("ping frame", ping_frame() == b"\xf0\x7d\x00\xf7")
    ck("peek frame",
       peek_frame(0x60000000, 16).hex()
       == "f07d01" + nib((0x60000000).to_bytes(4, "big")).hex()
       + nib((16).to_bytes(2, "big")).hex() + "f7")
    ck("dma2 frame",
       dma2_frame(0x01200000, 64).hex()
       == "f07d08" + nib((0x01200000).to_bytes(4, "big")).hex()
       + nib((64).to_bytes(2, "big")).hex() + "f7")
    ck("lcd frame", lcd_frame(1, b"hi").hex() == "f07d06016869f7")
    ck("call frame",
       call_frame(0x60010000, 1, 2, 3, 4).hex()
       == "f07d03" + nib((0x60010000).to_bytes(4, "big")).hex()
       + nib((1).to_bytes(4, "big")).hex() + nib((2).to_bytes(4, "big")).hex()
       + nib((3).to_bytes(4, "big")).hex() + nib((4).to_bytes(4, "big")).hex() + "f7")
    ck("lcdraw frame", lcdraw_frame([(0, 1), (1, 0x41)]).hex() == "f07d0a" + nib(bytes([0, 1, 1, 0x41])).hex() + "f7")
    ck("cpuinfo frame", cpuinfo_frame().hex() == "f07d0bf7")
    ck("reattach frame", reattach_frame().hex() == "f07d07f7")
    ck("spiflash frame",
       dump_read_frame(C_SPIFLASH, 0x4C, 4).hex()
       == "f07d0c" + nib((0x4C).to_bytes(4, "big")).hex()
       + nib((4).to_bytes(2, "big")).hex() + "f7")
    ck("nor frame", dump_read_frame(C_NOR, 0x10, 8).hex().startswith("f07d0d"))
    ck("subcpu frame", dump_read_frame(C_SUBCPU, 0, 16).hex().startswith("f07d0e"))
    ck("panel frame", panel_frame(PANEL_SUB["drain"]).hex() == "f07d0f02f7")
    sample = bytes.fromhex(
        "fefc802f01802f0092004192003f90327f913200a2017fa0007f")
    evs = decode_panel_events(sample)
    ck("panel decode counts", len(evs) == 10)
    ck("panel decode enter press/release",
       [e[2] for e in evs if e[0] == "button" and e[1] == "ENTER"] == [1, 0])
    ck("panel decode VALUE encoder",
       [e[2] for e in evs if e[0] == "encoder" and e[1] == "VALUE"] == [1, -1])
    ck("panel decode SHUFFLE absolute",
       [e[2] for e in evs if e[0] == "absolute" and e[1] == "SHUFFLE"] == [0x7F, 0x80])
    ck("panel decode pressure pad",
       [(e[1], e[2]) for e in evs if e[0] == "pressure-pad"]
       == [("pressure-pad pressure", 0x7F), ("pressure-pad contact/gate", 0x7F)])
    ck("panel map completeness",
       set(PANEL_BUTTONS) == set(range(0x00, 0x39)) and len(PANEL_ABSOLUTE) == 54)

    dev = MockDevice()
    d = UsbDiag(dev)
    ck("ping version", d.ping() == 0x0500)   # mock advertises 0x0500
    st = d.status()
    ck("status decoded", st["version"] == 0x0500 and st["configured"] and st["high_speed"])
    ck("poke SDRAM", d.poke(0x60010000, bytes(range(16))) == 16)
    ck("peek back", d.peek(0x60010000, 16) == bytes(range(16)))
    ck("dump chunked", d.dump(0x60010000, 16) == bytes(range(16)))

    for name, fn, exc in [
        ("peek forbidden MMIO guard", lambda: d.peek(0x40000000, 4), GuardrailError),
        ("peek forbidden forced ok", lambda: d.peek(0x40000000, 4, force=True), None),
        ("poke forbidden MMIO guard", lambda: d.poke(0x40000000, b"\0"), GuardrailError),
        ("poke image area guard", lambda: d.poke(0x60000000, b"\0"), GuardrailError),
        ("peek length cap", lambda: d.peek(0x60000000, PEEK_CAP + 1), DiagError),
        ("dma misaligned NAK", lambda: d.dma(0x01200001, 4), DiagNak),
        ("dma out-of-range NAK", lambda: d.dma(0x01204000, 4), DiagNak),
        ("lcd too long", lambda: d.lcd(0, "x" * 17), DiagError),
    ]:
        try:
            fn()
            ck(name, exc is None)
        except Exception as e:
            ck(name, exc is not None and isinstance(e, exc), f"{type(e).__name__}")

    status, data = d.dma(0x01200000, 24)
    ck("dma2 status/len/data", status == 1 and len(data) == 24 and data == dev.rom[:24])
    st = d.status()
    ck("status last_dma", st["last_dma_addr"] == 0x01200000 and st["last_dma_len"] == 24)
    s, legacy = d.dma_legacy_stage(0x01200000)
    ck("legacy dma stage", s == 1 and len(legacy) == 64 and legacy == dev.rom[:64])
    ck("lcd row 1", d.lcd(1, "hello") == 1 and bytes(dev.lcd_rows[1]).strip() == b"hello")
    ck("call mock", d.call(0x60010000, 0x1234) == (0x60010000 ^ 0x1234))
    ck("run mock upload+call", d.run(0x60010010, b"\x70\x47", 0x55) == (0x60010010 ^ 0x55))
    ck("lcdraw count", d.lcd_raw([(0, 1), (1, 0x41)]) == 2)
    ck("cpuinfo decoded", d.cpuinfo()["CPUID"] == 0x410FC270 and d.cpuinfo()["MSP"] == 0x01050800)
    d.reattach()
    ck("reattach", d.status()["reattach_count"] == 1)
    # Read-only persistent-store dump commands (mock transport).
    sf = d.spiflash(0x20, 16)
    ck("spiflash read", sf == bytes(((0x20 + i) * 13 + 7) & 0xFF for i in range(16)))
    ck("spiflash dump chunked",
       d.spiflash_dump(0x10, 0x110) == bytes(((0x10 + i) * 13 + 7) & 0xFF for i in range(0x100)))
    ck("nor read", d.nor(0x1000, 16) == bytes(((0x1000 + i) * 29 + 3) & 0xFF for i in range(16)))
    ck("nor dump chunked",
       d.nor_dump(0x80, 0x180) == bytes(((0x80 + i) * 29 + 3) & 0xFF for i in range(0x100)))
    ck("subcpu read", d.subcpu(0x40, 16) == bytes(((0x40 + i) * 7 + 0x79) & 0xFF for i in range(16)))
    ck("subcpu dump chunked",
       d.subcpu_dump(0x80, 0x180) == bytes(((0x80 + i) * 7 + 0x79) & 0xFF for i in range(0x100)))
    st, pdata = d.panel("start")
    ck("panel start", (st & 5) == 5 and pdata == b"")
    st, pdata = d.panel("status")
    ck("panel status snapshot", (st & 5) == 5 and pdata == b"\xb0\x00\x2a\x00")
    st, pdata = d.panel("drain")
    ck("panel drain clears", pdata == b"\xb0\x00\x2a\x00")
    st, pdata = d.panel("status")
    ck("panel empty after drain", pdata == b"")
    st, pdata = d.panel("stop")
    ck("panel stop", (st & 1) == 0)
    ck("core1 512K peek gate", len(d.peek(0x0117FFF0, 16)) == 16)
    for name, fn, exc in [
        ("spiflash out-of-range guard", lambda: d.spiflash(SPIFLASH_SIZE - 4, 8), GuardrailError),
        ("nor out-of-range guard", lambda: d.nor(NOR_SIZE - 4, 8), GuardrailError),
        ("subcpu out-of-range guard", lambda: d.subcpu(SUBCPU_SIZE - 4, 8), GuardrailError),
        ("spiflash over-cap guard", lambda: d.spiflash(0, DUMP_CAP + 1), DiagError),
        ("spiflash bad-length NAK",
         lambda: d._unwrap(dev.xfer(dump_read_frame(C_SPIFLASH, 0, 0)), C_SPIFLASH), DiagNak),
    ]:
        try:
            fn()
            ck(name, exc is None)
        except Exception as e:
            ck(name, exc is not None and isinstance(e, exc), f"{type(e).__name__}")
    ck("unknown cmd NAK", (dev.xfer(b"\xf0\x7d\x7f\xf7") == NAK))

    print("\n" + ("PASS" if not fails else f"FAIL ({len(fails)}): {fails}"))
    return 0 if not fails else 1


def _print_help():
    print(
        "usage: usbdiag_host.py [--port <substr>] [--timeout <sec>] <command> [args]\n"
        "\n"
        "commands:\n"
        "  ports                          list USB-MIDI ports seen by mido\n"
        "  ping                           firmware PING / protocol version\n"
        "  status                         decoded STATUS record\n"
        "  peek <addr> [len]              read memory (len <= 128, default 16)\n"
        "  dump <addr> <len>              chunked PEEK + hexdump\n"
        "  poke <addr> <hex> [--force]    write bytes in SDRAM/SRAM (MMIO needs UNSAFE build)\n"
        "  call <addr> [r0 r1 r2 r3]      call Thumb code (requires UNSAFE firmware build)\n"
        "  run <addr> <hexcode> [r0..r3]  upload+call (requires UNSAFE firmware build)\n"
        "  lcdcmd <hexbytes>              raw ST7036 commands (rs=0)\n"
        "  lcddata <hexbytes>             raw ST7036 data bytes (rs=1)\n"
        "  cpuinfo                        SCB/core register snapshot\n"
        "  dma <addr> [len]               mask-ROM DMA (len 1..64, default 64)\n"
        "  dmadump <lo> <hi> <out|->      dump mask ROM range via 64-byte DMA2\n"
        "  spiflash <off> [len]           read boot SPI flash bytes (len <= 128)\n"
        "  spiflashdump <lo> <hi> <out|-> dump boot SPI flash range (read-only fast read)\n"
        "  nor <off> [len]                read external NOR bytes (len <= 128)\n"
        "  nordump <lo> <hi> <out|->      dump external NOR range (read-only x16 port)\n"
        "  subcpu <off> [len]             read panel sub-CPU flash bytes (len <= 128)\n"
        "  subcpudump <lo> <hi> <out|->   dump panel sub-CPU flash (read-only STM32 0x11)\n"
        "  panel <start|stop|drain|clear|status> [--decode]  passive channel-4 panel RX listener\n"
        "  memdump <lo> <hi> <out|->      dump PEEK-readable memory range to file/stdout\n"
        "  lcd <0|1> <text>               show status text on one LCD row\n"
        "  reattach                       pulse USB D+ detach/re-attach\n"
        "  selftest                       offline mock protocol test\n"
        "\n"
        "Memory gates: PEEK allows SDRAM/MMIO/TCM/SRAM/CORE1 0x01100000-0x01180000\n"
        "and DSP 0x41000000-0x42000000; POKE allows SRAM and SDRAM >= 0x60010000\n"
        "only in the default safe build. MMIO PEEK requires --force on the host.\n"
        "DMA reads only mask ROM 0x01200000-0x01204000. SPIFLASH/NOR/SUBCPU are\n"
        "read-only (no erase/program/write path); subcpu needs --timeout 5 on first use.\n")


def _cli(argv):
    port = None
    timeout = 1.0
    force = False
    decode = False
    rest = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--port" and i + 1 < len(argv):
            port = argv[i + 1]
            i += 2
        elif a == "--timeout" and i + 1 < len(argv):
            timeout = float(argv[i + 1])
            i += 2
        elif a == "--force":
            force = True
            i += 1
        elif a == "--decode":
            decode = True
            i += 1
        else:
            rest.append(a)
            i += 1
    if not rest or rest[0] in ("-h", "--help", "help"):
        _print_help()
        return 0
    cmd, args = rest[0], rest[1:]
    if cmd == "selftest":
        return _selftest()
    if cmd == "ports":
        import mido
        print("OUT", mido.get_output_names())
        print("IN", mido.get_input_names())
        return 0

    if cmd in ("subcpu", "subcpudump") and timeout < 5.0:
        timeout = 5.0   # first subcpu access resets/syncs the panel bootloader (~0.5 s)
    t = MidoTransport(port=port, timeout=timeout)
    d = UsbDiag(t)
    try:
        if cmd == "ping":
            ver = d.ping()
            print(f"pong: version=0x{ver:04x}")
            return 0
        if cmd == "status":
            st = d.status()
            print(f"version:       0x{st['version']:04x}")
            print(f"configured:    {'yes' if st['configured'] else 'no'}")
            print(f"speed:         {'high' if st['high_speed'] else 'full'}")
            print(f"last_dma:      status={st['last_dma_status']} "
                  f"addr=0x{st['last_dma_addr']:08x} len={st['last_dma_len']}")
            print(f"frames:        rx={st['rx_frames']} tx={st['tx_frames']}")
            print(f"reattach_count:{st['reattach_count']}")
            return 0
        if cmd == "panel":
            sub = args[0] if args else "drain"
            if sub not in PANEL_SUB:
                raise DiagError("usage: panel <start|stop|drain|clear|status>")
            status, data = d.panel(sub)
            print(f"panel {sub}: capturing={bool(status & 1)} "
                  f"overflow={bool(status & 2)} link={bool(status & 4)} "
                  f"bytes={len(data)}")
            if data:
                print(f"  data: {data.hex()}")
                if decode:
                    for kind, name, val, _ in decode_panel_events(data):
                        if kind == "heartbeat":
                            continue
                        print(f"  {kind}: {name} value={val}")
            return 0
        if cmd == "peek":
            if not args:
                raise DiagError("usage: peek <addr> [len]")
            addr = int(args[0], 0)
            n = int(args[1], 0) if len(args) > 1 else 16
            data = d.peek(addr, n, force=force)
            print(f"peek 0x{addr:08x} [{n}]: {data.hex()}")
            return 0
        if cmd == "dump":
            if len(args) < 2:
                raise DiagError("usage: dump <addr> <len>")
            addr = int(args[0], 0)
            n = int(args[1], 0)
            data = d.dump(addr, n, force=force)
            print(hexdump(data, addr))
            return 0
        if cmd == "poke":
            if len(args) < 2:
                raise DiagError("usage: poke <addr> <hex>")
            addr = int(args[0], 0)
            data = bytes.fromhex(args[1])
            written = d.poke(addr, data, force=force)
            print(f"poke 0x{addr:08x} [{written}]: wrote {written} bytes")
            return 0
        if cmd == "call":
            if not args:
                raise DiagError("usage: call <addr> [r0 r1 r2 r3]")
            addr = int(args[0], 0)
            regs = [int(x, 0) for x in args[1:5]] + [0, 0, 0, 0]
            ret = d.call(addr, *regs[:4])
            print(f"call 0x{addr:08x}(r0=0x{regs[0]:x} r1=0x{regs[1]:x} "
                  f"r2=0x{regs[2]:x} r3=0x{regs[3]:x}): ret=0x{ret:08x}")
            return 0
        if cmd == "run":
            if len(args) < 2:
                raise DiagError("usage: run <addr> <hexcode> [r0 r1 r2 r3]")
            addr = int(args[0], 0)
            code = bytes.fromhex(args[1])
            regs = [int(x, 0) for x in args[2:6]] + [0, 0, 0, 0]
            ret = d.run(addr, code, *regs[:4])
            print(f"run 0x{addr:08x} [{len(code)} B] -> ret=0x{ret:08x}")
            return 0
        if cmd == "lcdcmd":
            if not args:
                raise DiagError("usage: lcdcmd <hexbytes>")
            raw = bytes.fromhex("".join(args))
            n = d.lcd_cmds(raw)
            print(f"lcdcmd: sent {n} command byte(s)")
            return 0
        if cmd == "lcddata":
            if not args:
                raise DiagError("usage: lcddata <hexbytes>")
            raw = bytes.fromhex("".join(args))
            n = d.lcd_data(raw)
            print(f"lcddata: sent {n} data byte(s)")
            return 0
        if cmd == "cpuinfo":
            ci = d.cpuinfo()
            for k, v in ci.items():
                if k == "CONTROL/PRIMASK/FAULTMASK/BASEPRI":
                    print(f"{k}: control=0x{v & 0xff:02x} primask=0x{(v>>8)&0xff:02x} "
                          f"faultmask=0x{(v>>16)&0xff:02x} basepri=0x{(v>>24)&0xff:02x}")
                else:
                    print(f"{k}: 0x{v:08x}")
            return 0
        if cmd == "dma":
            if not args:
                raise DiagError("usage: dma <addr> [len]")
            src = int(args[0], 0)
            n = int(args[1], 0) if len(args) > 1 else 64
            status, data = d.dma(src, n)
            print(f"dma 0x{src:08x} [{n}]: status={status} "
                  f"({'ok' if status == 1 else 'TIMEOUT'})")
            print(f"  data: {data.hex()}")
            return 0
        if cmd == "dmadump":
            if len(args) < 3:
                raise DiagError("usage: dmadump <lo> <hi> <out|->")
            lo, hi, out = int(args[0], 0), int(args[1], 0), args[2]
            data = d.dmadump(lo, hi)
            if out == "-":
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
                print(f"dumped {len(data)} bytes to stdout (sha256 "
                      f"{hashlib.sha256(data).hexdigest()})", file=sys.stderr)
            else:
                with open(out, "wb") as f:
                    f.write(data)
                print(f"dumped {len(data)} bytes -> {out}  "
                      f"sha256 {hashlib.sha256(data).hexdigest()}")
            return 0
        if cmd in ("spiflash", "nor", "subcpu"):
            if not args:
                raise DiagError(f"usage: {cmd} <offset> [len]")
            off = int(args[0], 0)
            n = int(args[1], 0) if len(args) > 1 else 16
            data = getattr(d, cmd)(off, n)
            print(f"{cmd} 0x{off:x} [{n}]: {data.hex()}")
            return 0
        if cmd in ("spiflashdump", "nordump", "subcpudump", "memdump"):
            if len(args) < 3:
                raise DiagError(f"usage: {cmd} <lo> <hi> <out|->")
            lo, hi, out = int(args[0], 0), int(args[1], 0), args[2]
            if cmd == "spiflashdump":
                data = d.spiflash_dump(lo, hi)
            elif cmd == "nordump":
                data = d.nor_dump(lo, hi)
            elif cmd == "subcpudump":
                data = d.subcpu_dump(lo, hi)
            else:
                data = d.memdump(lo, hi, force=force)
            if out == "-":
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
                print(f"dumped {len(data)} bytes to stdout (sha256 "
                      f"{hashlib.sha256(data).hexdigest()})", file=sys.stderr)
            else:
                with open(out, "wb") as f:
                    f.write(data)
                print(f"dumped {len(data)} bytes -> {out}  "
                      f"sha256 {hashlib.sha256(data).hexdigest()}")
            return 0
        if cmd == "lcd":
            if len(args) < 1:
                raise DiagError("usage: lcd <0|1> <text>")
            row = int(args[0], 0)
            text = " ".join(args[1:]) if len(args) > 1 else ""
            d.lcd(row, text)
            print(f"lcd row {row}: {text!r}")
            return 0
        if cmd == "reattach":
            d.reattach()
            print("reattach ACK received; USB D+ pulsed (device will re-enumerate)")
            return 0
        raise DiagError(f"unknown command: {cmd}")
    finally:
        t.close()


if __name__ == "__main__":
    rc = 0
    try:
        rc = _cli(sys.argv[1:])
    except DiagNak:
        print("NAK: device refused the request (safety gate or malformed)", file=sys.stderr)
        rc = 1
    except GuardrailError as e:
        print(f"GUARDRAIL: {e}", file=sys.stderr)
        rc = 1
    except (DiagError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        rc = 1
    sys.stdout.flush()
    sys.stderr.flush()
    # rtmidi can hang at interpreter shutdown on macOS; hard-exit after flush.
    os._exit(rc)
