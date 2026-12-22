// BPS binary-patch applier — verifies source + target CRC32. No deps.
// BPS format + its reference VLV/action decode: https://www.romhacking.net/documents/746/
// Credit to RomPatcher.js by Marc Robledo (MIT), which implements the same format;
// this applier shares that canonical decode. Licensed MIT — see LICENSES/MIT.txt
// and the REUSE.toml annotation for flasher/src/lib/bps.ts.

const CRC_TABLE: Uint32Array = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

export function crc32(bytes: Uint8Array, start = 0, end = bytes.length): number {
  let c = 0xffffffff;
  for (let i = start; i < end; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function readNumber(buf: Uint8Array, pos: number): [number, number] {
  let data = 0;
  let shift = 1;
  for (;;) {
    const x = buf[pos++];
    data += (x & 0x7f) * shift;
    if (x & 0x80) break;
    shift <<= 7;
    data += shift;
  }
  return [data, pos];
}

function u32le(buf: Uint8Array, pos: number): number {
  return (buf[pos] | (buf[pos + 1] << 8) | (buf[pos + 2] << 16) | (buf[pos + 3] << 24)) >>> 0;
}

export function applyBps(source: Uint8Array, patch: Uint8Array): Uint8Array {
  if (!(patch[0] === 0x42 && patch[1] === 0x50 && patch[2] === 0x53 && patch[3] === 0x31))
    throw new Error("not a BPS patch (bad magic)");

  const end = patch.length - 12;
  const patchCrcStored = u32le(patch, patch.length - 4);
  if (crc32(patch, 0, patch.length - 4) !== patchCrcStored)
    throw new Error("patch file is corrupt (patch CRC mismatch)");

  const srcCrcStored = u32le(patch, end);
  if (crc32(source) !== srcCrcStored)
    throw new Error("this firmware file does not match the patch's expected base (source CRC mismatch)");

  let pos = 4;
  let n: number;
  [n, pos] = readNumber(patch, pos);
  const srcSize = n;
  [n, pos] = readNumber(patch, pos);
  const tgtSize = n;
  [n, pos] = readNumber(patch, pos);
  pos += n; // metadata
  if (source.length !== srcSize) throw new Error(`source size ${source.length} != expected ${srcSize}`);

  const out = new Uint8Array(tgtSize);
  let outPos = 0;
  let srcRel = 0;
  let tgtRel = 0;
  while (pos < end) {
    let val: number;
    [val, pos] = readNumber(patch, pos);
    const cmd = val & 3;
    const len = (val >>> 2) + 1;
    if (cmd === 0) {
      for (let i = 0; i < len; i++, outPos++) out[outPos] = source[outPos];
    } else if (cmd === 1) {
      for (let i = 0; i < len; i++, outPos++) out[outPos] = patch[pos++];
    } else if (cmd === 2) {
      let d: number;
      [d, pos] = readNumber(patch, pos);
      srcRel += d & 1 ? -(d >>> 1) : d >>> 1;
      for (let i = 0; i < len; i++) out[outPos++] = source[srcRel++];
    } else {
      let d: number;
      [d, pos] = readNumber(patch, pos);
      tgtRel += d & 1 ? -(d >>> 1) : d >>> 1;
      for (let i = 0; i < len; i++) out[outPos++] = out[tgtRel++];
    }
  }
  const tgtCrcStored = u32le(patch, end + 4);
  if (crc32(out) !== tgtCrcStored) throw new Error("patched output CRC mismatch");
  return out;
}
