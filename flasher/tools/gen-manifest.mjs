#!/usr/bin/env node
// Generate the flasher's mod manifest from the CFW build tree — the single
// source of truth, shared with the firmware build system (no separate area, no
// hand-maintained catalog):
//
//   src/cfw/targets/<t>/target.json   fingerprints.update_file -> a base entry
//   src/cfw/builds/<b>/build.json     a "bps" block -> a publishable mod
//   src/cfw/builds/<b>/bps/patch.bps  the clean binary diff, built by the owner
//                                     (tools/make_bps.py) and committed
//
// A build publishes a mod only if it declares a `bps` block AND its
// bps/patch.bps exists — the BPS diff is an optional add-on; any target can
// have one. Adding a mod = give a build a bps block + commit its patch.bps.
//
// No Roland firmware is needed: a BPS patch self-describes via three CRC-32s in
// its footer. We verify the patch CRC (not corrupt) and that the patch was built
// against the declared base (source CRC + target size match the base's
// update-file fingerprint). The *result* SHA-256 can't be recomputed without the
// firmware, so it is author-attested in the bps block and re-verified in the
// browser, against the user's own file, after the patch is applied.
//
// Usage:  node tools/gen-manifest.mjs <outDir>   (run with cwd = flasher/)
//   writes <outDir>/manifest.json and copies each patch to <outDir>/mods/<id>.bps

import { readFileSync, writeFileSync, readdirSync, mkdirSync, copyFileSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const CFW = join(REPO, "src", "cfw");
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

// ---- bases: one per target that carries a publishable update-file fingerprint ----
const targetsDir = join(CFW, "targets");
const bases = {};
for (const t of readdirSync(targetsDir, { withFileTypes: true }).filter((d) => d.isDirectory())) {
  const tj = join(targetsDir, t.name, "target.json");
  if (!existsSync(tj)) continue;
  const tgt = JSON.parse(readFileSync(tj, "utf8"));
  const uf = tgt.fingerprints && tgt.fingerprints.update_file;
  if (!uf || !uf.id) continue; // standalone-only target: no stock update file to patch
  bases[uf.id] = {
    id: uf.id,
    device: uf.device,
    version: uf.version,
    upload_name: uf.upload_name,
    inner_name: uf.inner_name,
    size: uf.size,
    sha256: uf.sha256,
    crc32: uf.crc32,
    zip_name: uf.zip_name,
    zip_sha256: uf.zip_sha256,
    source_note: uf.source_note,
    source_url: uf.source_url,
  };
}

// ---- mods: one per build that declares a bps block and has a committed patch ----
const buildsDir = join(CFW, "builds");
mkdirSync(join(OUT, "mods"), { recursive: true });
const mods = [];
for (const name of readdirSync(buildsDir, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort()) {
  const bj = join(buildsDir, name, "build.json");
  if (!existsSync(bj)) continue;
  const b = JSON.parse(readFileSync(bj, "utf8"));
  if (!b.bps) continue; // this build publishes no mod
  const meta = b.bps;
  const id = meta.id || name;
  const patchPath = join(buildsDir, name, "bps", "patch.bps");
  if (!existsSync(patchPath))
    die(`${id}: build.json has a bps block but bps/patch.bps is missing — build it with tools/make_bps.py`);

  const base = bases[b.target];
  if (!base) die(`${id}: build target "${b.target}" has no publishable update-file fingerprint`);
  const bps = parseBps(readFileSync(patchPath), id);
  if (base.crc32 && hex8(bps.srcCrc) !== base.crc32.toLowerCase())
    die(`${id}: patch source CRC ${hex8(bps.srcCrc)} != base ${base.id} crc32 ${base.crc32} — patch was not built against this base`);
  if (base.size != null && base.size !== bps.tgtSize)
    die(`${id}: patch target size ${bps.tgtSize} != base ${base.id} size ${base.size}`);
  if (!meta.result_sha256) die(`${id}: bps block has no result_sha256`);

  const version = (b.version && b.version.semver) || meta.version || "0";
  copyFileSync(patchPath, join(OUT, "mods", `${id}.bps`));
  mods.push({
    id,
    name: meta.name,
    summary: meta.summary,
    detail: meta.detail,
    base: b.target,
    version,
    patch: `mods/${id}.bps`,
    result_size: bps.tgtSize,
    result_sha256: meta.result_sha256,
  });
  console.log(`gen-manifest: ${id}  v${version}  src=${hex8(bps.srcCrc)} tgt=${bps.tgtSize}B  ok`);
}

const manifest = {
  generated: new Date().toISOString(),
  bases: Object.values(bases),
  mods,
};
writeFileSync(join(OUT, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
console.log(`gen-manifest: wrote ${join(OUT, "manifest.json")} (${Object.keys(bases).length} base(s), ${mods.length} mod(s))`);
