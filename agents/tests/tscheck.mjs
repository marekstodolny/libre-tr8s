// Offline gate for T3 workflow .ts files: they are never type-checked and run under
// Node type-stripping, so the most we can verify without the live T3 server is that the
// file is (a) erasable TypeScript (strips cleanly) and (b) valid ESM once stripped.
// Usage: node agents/tests/tscheck.mjs <file.ts> [...more.ts]
import { stripTypeScriptTypes } from "node:module";
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";

const files = process.argv.slice(2);
if (files.length === 0) {
  console.error("usage: node agents/tests/tscheck.mjs <file.ts> [...]");
  process.exit(2);
}

let bad = 0;
for (const f of files) {
  let js;
  try {
    js = stripTypeScriptTypes(readFileSync(f, "utf8"), { mode: "strip" });
  } catch (e) {
    console.error(`${f}: NOT erasable TypeScript: ${e.message}`);
    bad++;
    continue;
  }
  const out = join(mkdtempSync(join(tmpdir(), "tscheck-")), "x.mjs");
  writeFileSync(out, js);
  try {
    execFileSync(process.execPath, ["--check", out], { stdio: "pipe" });
  } catch (e) {
    console.error(`${f}: ESM syntax error: ${(e.stderr || "").toString() || e.message}`);
    bad++;
    continue;
  }
  console.log(`${f}: erasable TS + valid ESM syntax OK`);
}
process.exit(bad === 0 ? 0 : 1);
