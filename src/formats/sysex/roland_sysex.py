"""Generic Roland-style SysEx framing: checksum, 7-bit packing, wrap/unwrap. Stdlib only.

A frame is ``F0 <prefix> <body> <checksum> F7`` where the checksum covers the *body* only.
The *prefix* is everything between F0 and the body (manufacturer, device id, model id,
command, ...). The caller supplies it, so nothing about the TR-8S model id is baked in here:
that value is an open question (see docs/analysis/open-questions.md). Use ``Prefix`` to
assemble one with an explicit model id.

This module has no MIDI dependency; it only builds and parses byte strings.
"""

from dataclasses import dataclass

ROLAND_ID = 0x41


class SysexError(Exception):
    """Base class for framing/checksum/decode problems."""


class FrameError(SysexError):
    """The bytes are not a well-formed frame."""


class ChecksumError(FrameError):
    def __init__(self, got: int, expected: int):
        self.got, self.expected = got, expected
        super().__init__(f"checksum mismatch: got 0x{got:02X}, computed 0x{expected:02X}")


def checksum(body: bytes) -> int:
    """Roland checksum: the 7-bit value that makes ``sum(body) + checksum`` a multiple of 128."""
    return (0x80 - (sum(bytes(body)) & 0x7F)) & 0x7F


@dataclass(frozen=True)
class Prefix:
    """Header bytes between F0 and the body. ``model_id`` has no default on purpose."""

    model_id: bytes
    device_id: int = 0x10
    manufacturer: int = ROLAND_ID

    def bytes(self, command: bytes = b"") -> bytes:
        for v in (self.manufacturer, self.device_id, *self.model_id, *command):
            if not 0 <= v <= 0x7F:
                raise ValueError(f"header byte out of 7-bit range: 0x{v:02X}")
        return bytes((self.manufacturer, self.device_id)) + bytes(self.model_id) + bytes(command)


def wrap(prefix: bytes, body: bytes) -> bytes:
    """Build ``F0 prefix body checksum F7``. All bytes in prefix and body must be 7-bit."""
    prefix, body = bytes(prefix), bytes(body)
    if any(b > 0x7F for b in prefix + body):
        raise ValueError("prefix/body bytes must be 7-bit values")
    return b"\xf0" + prefix + body + bytes((checksum(body), 0xF7))


def unwrap(frame: bytes, prefix: bytes) -> bytes:
    """Validate a frame against ``prefix`` and its checksum; return the body."""
    raw, prefix = bytes(frame), bytes(prefix)
    if len(raw) < len(prefix) + 3:
        raise FrameError(f"frame too short ({len(raw)} bytes)")
    if raw[0] != 0xF0 or raw[-1] != 0xF7:
        raise FrameError("frame does not start with F0 / end with F7")
    if raw[1 : 1 + len(prefix)] != prefix:
        raise FrameError("unexpected header: " + format_hex(raw[1 : 1 + len(prefix)]))
    body, got = raw[1 + len(prefix) : -2], raw[-2]
    expected = checksum(body)
    if got != expected:
        raise ChecksumError(got, expected)
    return body


def pack_septets(value: int, width: int) -> bytes:
    """Big-endian 7-bit groups: ``width`` bytes carrying ``7 * width`` bits."""
    if width < 1 or not 0 <= value < 1 << (7 * width):
        raise ValueError(f"value 0x{value:X} does not fit in {width} septet(s)")
    return bytes((value >> (7 * i)) & 0x7F for i in reversed(range(width)))


def unpack_septets(data: bytes) -> int:
    value = 0
    for b in bytes(data):
        if b > 0x7F:
            raise ValueError(f"not a 7-bit value: 0x{b:02X}")
        value = (value << 7) | b
    return value


def encode_nibbles(data: bytes) -> bytes:
    """Bytes as 7-bit nibble pairs, high nibble first."""
    return bytes(n for b in bytes(data) for n in (b >> 4, b & 0x0F))


def decode_nibbles(data: bytes) -> bytes:
    data = bytes(data)
    if len(data) % 2:
        raise SysexError(f"nibble payload has odd length ({len(data)})")
    out = bytearray()
    for i in range(0, len(data), 2):
        hi, lo = data[i], data[i + 1]
        if hi > 0x0F or lo > 0x0F:
            raise SysexError(f"nibble out of range at offset {i}: 0x{hi:02X} 0x{lo:02X}")
        out.append((hi << 4) | lo)
    return bytes(out)


def format_hex(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in bytes(data))
