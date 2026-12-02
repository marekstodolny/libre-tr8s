# init-param

`preset_container.py` — inspect, decode and verify the factory preset container (`init_param`, magic
`INIT`). Python standard library only. The format is described in
[`docs/analysis/formats/init-param.md`](../../../docs/analysis/formats/init-param.md).

```sh
python3 -I preset_container.py header   <init_param file>
python3 -I preset_container.py decode   <file> [-o out.bin] [--stream N]
python3 -I preset_container.py sections <file>
python3 -I preset_container.py strings  <file> [--all]
python3 -I preset_container.py verify   <file>   # copies identical, trailer CRC, every section checksum
```

It contains an Okumura LZSS decoder and a matching encoder; the encoder exists to build test
fixtures. The tool only reads: it does not repack or modify the container.

```sh
make test-public   # synthetic containers (CI)
make test-byo      # verify init_param files under <repo>/artifacts/src/firmware/ (skips if none)
```

**Policy:** tool only. The input is your own file; never commit it or any decoded output (the
decoded data is the manufacturer's factory preset data). See `PUBLISHING-POLICY.md`.
