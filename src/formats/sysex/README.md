# sysex

`roland_sysex.py` — a small, dependency-free codec for Roland-style SysEx: checksum, 7-bit
(septet) packing, high-nibble-first payloads, and `wrap`/`unwrap` for
`F0 <prefix> <body> <checksum> F7` (the checksum covers the body).

The **prefix** (manufacturer, device id, **model id**, command) is supplied by the caller. The
TR-8S model id is an open question (see `docs/analysis/open-questions.md`): `Prefix` has no
default for it on purpose. Once it is settled, a default or a TR-8S-specific layer can be added
on top without touching the codec.

```python
import roland_sysex as rs
prefix = rs.Prefix(model_id=b"...").bytes(command=b"...")   # you decide, for now
frame = rs.wrap(prefix, body)
body = rs.unwrap(frame, prefix)
```

```sh
make test-public   # checksum checked against a widely published Roland example frame
```

**Not here:** MIDI port handling and anything tied to modified firmware. No device I/O yet.
