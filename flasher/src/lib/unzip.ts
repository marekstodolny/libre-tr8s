// Minimal in-browser ZIP reader: central dir + STORED/DEFLATE via the native
// DecompressionStream. Ported from the vanilla spike. No deps.

const T: Uint32Array = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(b: Uint8Array): number {
  let c = 0xffffffff;
  for (let i = 0; i < b.length; i++) c = T[(c ^ b[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

const dv = (b: Uint8Array) => new DataView(b.buffer, b.byteOffset, b.byteLength);
const u16 = (b: Uint8Array, o: number) => dv(b).getUint16(o, true);
const u32 = (b: Uint8Array, o: number) => dv(b).getUint32(o, true);

async function inflateRaw(bytes: Uint8Array): Promise<Uint8Array> {
  const ds = new DecompressionStream("deflate-raw");
  const stream = new Blob([bytes as BlobPart]).stream().pipeThrough(ds);
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

interface Entry {
  name: string;
  method: number;
  crc: number;
  compSize: number;
  uncompSize: number;
  localOff: number;
}

function findEOCD(b: Uint8Array): number {
  for (let i = b.length - 22; i >= 0; i--) {
    if (b[i] === 0x50 && b[i + 1] === 0x4b && b[i + 2] === 0x05 && b[i + 3] === 0x06) return i;
  }
  throw new Error("not a zip file (no end-of-central-directory record)");
}

export function listEntries(b: Uint8Array): Entry[] {
  const eocd = findEOCD(b);
  const count = u16(b, eocd + 10);
  let p = u32(b, eocd + 16);
  const entries: Entry[] = [];
  for (let n = 0; n < count; n++) {
    if (u32(b, p) !== 0x02014b50) break;
    const method = u16(b, p + 10);
    const crc = u32(b, p + 16);
    const compSize = u32(b, p + 20);
    const uncompSize = u32(b, p + 24);
    const fnLen = u16(b, p + 28);
    const extraLen = u16(b, p + 30);
    const commentLen = u16(b, p + 32);
    const localOff = u32(b, p + 42);
    const name = new TextDecoder().decode(b.subarray(p + 46, p + 46 + fnLen));
    entries.push({ name, method, crc, compSize, uncompSize, localOff });
    p += 46 + fnLen + extraLen + commentLen;
  }
  return entries;
}

async function extractEntry(b: Uint8Array, e: Entry): Promise<Uint8Array> {
  if (u32(b, e.localOff) !== 0x04034b50) throw new Error("bad local header for " + e.name);
  const fnLen = u16(b, e.localOff + 26);
  const extraLen = u16(b, e.localOff + 28);
  const dataStart = e.localOff + 30 + fnLen + extraLen;
  const comp = b.subarray(dataStart, dataStart + e.compSize);
  let out: Uint8Array;
  if (e.method === 0) out = comp.slice();
  else if (e.method === 8) out = await inflateRaw(comp);
  else throw new Error("unsupported compression method " + e.method + " in " + e.name);
  if (crc32(out) !== e.crc) throw new Error("archive entry " + e.name + " is corrupt (CRC mismatch)");
  return out;
}

export function isZip(b: Uint8Array): boolean {
  return b.length > 4 && b[0] === 0x50 && b[1] === 0x4b && b[2] === 0x03 && b[3] === 0x04;
}

export async function extractFirmware(
  zipBytes: Uint8Array,
  innerName?: string,
): Promise<{ name: string; bytes: Uint8Array }> {
  const entries = listEntries(zipBytes).filter((e) => !e.name.endsWith("/"));
  const base = (n: string) => n.split("/").pop()!.toLowerCase();
  let e = innerName ? entries.find((x) => base(x.name) === innerName.toLowerCase()) : undefined;
  if (!e) e = entries.find((x) => base(x.name).endsWith(".bin"));
  if (!e) throw new Error("no firmware (.bin) found inside the archive");
  return { name: e.name, bytes: await extractEntry(zipBytes, e) };
}
