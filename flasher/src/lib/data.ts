import type { Catalog, FirmwareTarget } from "../types";

export const REPO = "marekstodolny/libre-tr8s";
export const RELEASES_API = `https://api.github.com/repos/${REPO}/releases`;
export const RELEASES_HTML = `https://github.com/${REPO}/releases`;
export const REPO_HTML = `https://github.com/${REPO}`;
export const ISSUES_HTML = `https://github.com/${REPO}/issues`;
export const DOCS_HTML = "https://marekstodolny.github.io/libre-tr8s/";

interface GhAsset {
  name: string;
  size: number;
  digest?: string;
  browser_download_url: string;
}
interface GhRelease {
  tag_name: string;
  name: string | null;
  body: string | null;
  draft: boolean;
  prerelease: boolean;
  assets: GhAsset[];
}

function cleanBody(md: string | null, title: string): string {
  if (!md) return "A community custom-firmware build.";
  const t = title.toLowerCase().trim();
  const line = md
    .split("\n")
    .map((l) => l.replace(/^#+\s*/, "").replace(/\*\*/g, "").trim())
    .find((l) => l && !l.startsWith("[") && l.toLowerCase() !== t && !/^v?\d+\.\d+/.test(l));
  return line ? line.slice(0, 220) : "A community custom-firmware build.";
}

export async function loadFirmware(): Promise<FirmwareTarget[]> {
  const r = await fetch(RELEASES_API, { headers: { Accept: "application/vnd.github+json" } });
  if (!r.ok) throw new Error("releases " + r.status);
  const releases: GhRelease[] = await r.json();
  const out: FirmwareTarget[] = [];
  for (const rel of releases) {
    if (rel.draft) continue;
    for (const a of rel.assets || []) {
      if (!a.name.toLowerCase().endsWith(".bin")) continue;
      out.push({
        type: "firmware",
        id: rel.tag_name + "/" + a.name,
        name: rel.name || rel.tag_name,
        version: rel.tag_name,
        device: "TR-8S",
        size: a.size,
        sha256: (a.digest || "").replace(/^sha256:/, ""),
        desc: cleanBody(rel.body, rel.name || rel.tag_name),
        url: a.browser_download_url,
        prerelease: rel.prerelease,
      });
    }
  }
  return out;
}

// The mod catalog is generated at build time from the CFW build tree
// (src/cfw/targets/*/target.json + src/cfw/builds/*/ with a bps block, see
// tools/gen-manifest.mjs) — nothing here is hand-maintained.
export async function loadCatalog(): Promise<Catalog> {
  const r = await fetch(`${import.meta.env.BASE_URL}manifest.json`);
  if (!r.ok) throw new Error("manifest " + r.status);
  return r.json();
}
