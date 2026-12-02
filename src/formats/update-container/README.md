# update-container

`update_container.py` — inspect, unpack, verify and repack the `TR8S_UP.bin` update container
(Python stdlib only).

```sh
python3 -I update_container.py info   <artifacts/src/firmware/<ver>/TR8S_UP.bin>
python3 -I update_container.py unpack <TR8S_UP.bin> <dir>
python3 -I update_container.py verify <TR8S_UP.bin>      # unpack + repack must be byte-identical
python3 -I update_container.py repack <dir> <out.bin>
```

The container is a plain GNU tar. `unpack` writes a manifest holding the original tar headers, so
an unchanged repack is byte-identical. The main program member is carried through **verbatim**;
this tool does not decrypt or re-encrypt anything.

```sh
make test-public   # synthetic container round-trips (CI)
make test-byo      # verify your own images under <repo>/artifacts/src/firmware/ (skips if none)
```

**Policy:** tool only. The input image is BYO; never commit images, unpacked members or repacked
output. See `PUBLISHING-POLICY.md`.
