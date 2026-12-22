export interface Base {
  id: string;
  device: string;
  version: string;
  upload_name: string;
  inner_name?: string;
  size: number;
  sha256: string;
  crc32?: string;
  zip_name?: string;
  zip_sha256?: string;
  source_note?: string;
  source_url?: string;
}

export interface Mod {
  id: string;
  name: string;
  summary: string;
  detail: string;
  base: string;
  version: string;
  patch: string;
  result_size?: number;
  result_sha256: string;
}

export interface Catalog {
  bases: Base[];
  mods: Mod[];
}

export interface FirmwareTarget {
  type: "firmware";
  id: string;
  name: string;
  version: string;
  device: string;
  size: number;
  sha256: string;
  desc: string;
  url: string;
  prerelease: boolean;
}

export interface ModTarget {
  type: "mod";
  id: string;
  name: string;
  version: string;
  device: string;
  desc: string;
  mod: Mod;
  base: Base;
}

// Bring-your-own patch: a .bps from any source, applied onto the user's own
// verified stock firmware. No catalog result hash — the BPS footer's source and
// target CRCs are the only integrity signal, and they can't vouch for intent.
export interface CustomPatchTarget {
  type: "custom";
  id: string;
  name: string;
  version: string;
  device: string;
  desc: string;
  base: Base;
}

export type Target = FirmwareTarget | ModTarget | CustomPatchTarget;
