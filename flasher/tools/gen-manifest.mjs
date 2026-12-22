#!/usr/bin/env node
// Generate the flasher's mod manifest from the committed source of truth:
//   bases/<id>.json          one per stock firmware generation (reference data)
//   mods/<id>/mod.json       one per mod (human metadata)
//   mods/<id>/patch.bps      the clean binary diff, co-located with its metadata
//
// There is no hand-maintained catalog. Adding a mod = drop a mods/<id>/ folder
// and commit; this script rebuilds manifest.json on every build.
//
// It never needs any Roland firmware: a BPS patch self-describes via three
// CRC-32s in its footer. We verify the patch CRC (not corrupt) and that the
// patch was built against the declared base (source CRC matches the base's
// fingerprint). The *result* SHA-256 can't be recomputed without the firmware,
// so it is author-attested in mod.json and re-verified in the browser, against
// the user's own file, after the patch is applied.
//
// Usage:  node tools/gen-manifest.mjs <outDir>   (run with cwd = flasher/)
//   writes <outDir>/manifest.json and copies each patch to <outDir>/mods/<id>.bps

import { readFileSync, writeFileSync, readdirSync, mkdirSync, copyFileSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = resolve(process.argv[2] || "dist");

function die(msg) {
  console.error("gen-manifest: " + msg);
  process.exit(1);
}

// ---- CRC-32 (IEEE, same polynomial as zlib) ----
function crc32(buf) {
  let crc = ~0 >>> 0;
  for (let i = 0; i < buf.length; i++) {
    crc ^= buf[i];
    for (let k = 0; k < 8; k++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (~crc) >>> 0;
}

// ---- BPS varint (little, length-prefixed continuation in high bit) ----
function readNumber(buf, pos) {
  let data = 0, shift = 1;
  for (;;) {
    const x = buf[pos++];
    data += (x & 0x7f) * shift;
    if (x & 0x80) break;
    shift *= 128;
    data += shift;
  }
  return [data, pos];
}

// Parse a .bps: verify its own CRC, return {srcSize, tgtSize, srcCrc, tgtCrc}.
function parseBps(buf, label) {
  if (buf.length < 4 + 3 + 12 || buf.toString("ascii", 0, 4) !== "BPS1")
    die(`${label}: not a BPS1 patch`);
  const end = buf.length;
  const patchCrc = buf.readUInt32LE(end - 4);
  if (crc32(buf.subarray(0, end - 4)) !== patchCrc)
    die(`${label}: patch CRC mismatch — file is corrupt`);
  const srcCrc = buf.readUInt32LE(end - 12);
  const tgtCrc = buf.readUInt32LE(end - 8);
  let pos = 4, srcSize, tgtSize, metaSize;
  [srcSize, pos] = readNumber(buf, pos);
  [tgtSize, pos] = readNumber(buf, pos);
  [metaSize, pos] = readNumber(buf, pos);
  return { srcSize, tgtSize, srcCrc, tgtCrc };
}

const hex8 = (n) => n.toString(16).padStart(8, "0");

// ---- bases ----
const basesDir = join(ROOT, "bases");
const bases = {};
for (const f of readdirSync(basesDir).filter((n) => n.endsWith(".json"))) {
  const b = JSON.parse(readFileSync(join(basesDir, f), "utf8"));
  if (!b.id) die(`${f}: base has no id`);
  bases[b.id] = b;
}

// ---- mods ----
const modsDir = join(ROOT, "mods");
mkdirSync(join(OUT, "mods"), { recursive: true });
const mods = [];
for (const id of readdirSync(modsDir, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort()) {
  const dir = join(modsDir, id);
  const metaPath = join(dir, "mod.json");
  const patchPath = join(dir, "patch.bps");
  if (!existsSync(metaPath)) die(`${id}: missing mod.json`);
  if (!existsSync(patchPath)) die(`${id}: missing patch.bps`);
  const m = JSON.parse(readFileSync(metaPath, "utf8"));
  const bps = parseBps(readFileSync(patchPath), id);

  const base = bases[m.base];
  if (!base) die(`${id}: unknown base "${m.base}"`);
  if (base.crc32 && hex8(bps.srcCrc) !== base.crc32.toLowerCase())
    die(`${id}: patch source CRC ${hex8(bps.srcCrc)} != base ${base.id} crc32 ${base.crc32} — patch was not built against this base`);
  if (m.result_size != null && m.result_size !== bps.tgtSize)
    die(`${id}: mod.json result_size ${m.result_size} != patch target size ${bps.tgtSize}`);
  if (!m.result_sha256) die(`${id}: mod.json has no result_sha256`);

  copyFileSync(patchPath, join(OUT, "mods", `${id}.bps`));
  mods.push({
    id: m.id || id,
    name: m.name,
    summary: m.summary,
    detail: m.detail,
    base: m.base,
    version: m.version,
    patch: `mods/${id}.bps`,
    result_size: bps.tgtSize,
    result_sha256: m.result_sha256,
  });
  console.log(`gen-manifest: ${id}  src=${hex8(bps.srcCrc)} tgt=${bps.tgtSize}B  ok`);
}

const manifest = {
  generated: new Date().toISOString(),
  bases: Object.values(bases),
  mods,
};
writeFileSync(join(OUT, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
console.log(`gen-manifest: wrote ${join(OUT, "manifest.json")} (${bases ? Object.keys(bases).length : 0} base(s), ${mods.length} mod(s))`);
