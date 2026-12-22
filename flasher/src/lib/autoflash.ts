// Experimental auto-copy: write the update straight onto the unit's mounted
// staging volume via the File System Access API, then read it back and verify.
//
// HARD LIMITS (honest):
//  - Chromium desktop only (Chrome/Edge/Opera/Brave 86+). Firefox & Safari have
//    no directory picker → callers must keep the manual download+drag flow.
//  - No browser can eject/unmount a volume (WebUSB is barred from mass-storage,
//    class 0x08). We flush with close() and then the human ejects. That stays theirs.
import { sha256hex } from "./hash";

// The TR-8S USB updater only accepts this exact filename on the drive root.
export const FLASH_NAME = "TR8S_UP.BIN";

export const autoflashSupported =
  typeof window !== "undefined" && "showDirectoryPicker" in window;

type DirPicker = (opts?: {
  mode?: "read" | "readwrite";
  id?: string;
  startIn?: string;
}) => Promise<FileSystemDirectoryHandle>;

export interface FlashResult {
  driveName: string;
  sha: string;
  size: number;
  verified?: boolean; // undefined when no expected hash was supplied
}

/** User picks a directory with readwrite access. Returns the handle so the
 *  caller can sanity-check its name before anything is written. */
export async function pickDrive(): Promise<FileSystemDirectoryHandle> {
  const picker = (window as unknown as { showDirectoryPicker?: DirPicker }).showDirectoryPicker;
  if (!picker) throw new Error("This browser can't write to the drive.");
  return picker({ mode: "readwrite", id: "tr8s-flash" });
}

/** Soft check that the picked volume looks like the unit's update drive.
 *  `dir.name` is the volume label on macOS/Linux ("TR-8S"); on Windows it can
 *  be a drive letter instead, so a false result means "ask", never "block". */
export function driveNameLooksRight(name: string, device: string): boolean {
  const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
  return norm(name).includes(norm(device)); // "TR-8S" → "tr8s"
}

export interface DriveScan {
  visible: number; // entries that aren't OS/hidden junk
  dirs: number;
  names: string[]; // a few sample names, flash file excluded
  busy: boolean; // looks like a real folder, not a blank/near-blank staging volume
}

// Junk that removable FAT volumes carry on their own — don't count it.
const JUNK = new Set(["system volume information", "$recycle.bin", "found.000"]);
const ignorable = (name: string) => name.startsWith(".") || JUNK.has(name.toLowerCase());

/** List the picked directory and judge whether it looks like a blank update
 *  volume. Never throws — a scan failure just reports "not busy". */
export async function scanDrive(dir: FileSystemDirectoryHandle): Promise<DriveScan> {
  type DirIter = { entries(): AsyncIterableIterator<[string, FileSystemHandle]> };
  let visible = 0;
  let dirs = 0;
  const names: string[] = [];
  try {
    let seen = 0;
    for await (const [name, handle] of (dir as unknown as DirIter).entries()) {
      if (++seen > 50) break; // enough to decide; don't walk a huge folder
      if (ignorable(name)) continue;
      visible++;
      if (handle.kind === "directory") dirs++;
      if (name.toUpperCase() === FLASH_NAME) continue; // our own file is fine
      if (names.length < 5) names.push(name);
    }
  } catch {
    return { visible: 0, dirs: 0, names: [], busy: false };
  }
  // Blank/near-blank (0 files, or just TR8S_UP.BIN) is expected. A folder with
  // several files or any subdirectory is probably the wrong place.
  const busy = dirs > 0 || names.length > 2;
  return { visible, dirs, names, busy };
}

/** Write TR8S_UP.BIN into the given directory, then read it back and hash it. */
export async function writeHandle(
  dir: FileSystemDirectoryHandle,
  bytes: Uint8Array,
  expectedSha?: string,
): Promise<FlashResult> {
  const handle = await dir.getFileHandle(FLASH_NAME, { create: true });
  const writable = await handle.createWritable();
  await writable.write(bytes as unknown as BufferSource);
  await writable.close(); // flush to the OS

  // Read it back off the drive and hash what actually landed.
  const readBack = new Uint8Array(await (await handle.getFile()).arrayBuffer());
  const sha = await sha256hex(readBack);

  return {
    driveName: dir.name,
    sha,
    size: readBack.length,
    verified: expectedSha ? sha === expectedSha : undefined,
  };
}

/** True when the user cancelled the picker/permission prompt (not an error). */
export function isAbort(e: unknown): boolean {
  return e instanceof DOMException && (e.name === "AbortError" || e.name === "NotAllowedError");
}
