import { useRef, useState, type ReactNode } from "react";
import { autoflashSupported, pickDrive, writeHandle, driveNameLooksRight, scanDrive, isAbort, FLASH_NAME, type DriveScan } from "../lib/autoflash";
import { sha256hex } from "../lib/hash";
import { StatusRow } from "./shared";
import { Flask, DriveWrite, Eject, Check, X, Warn, Upload } from "./icons";

type State = "ready" | "working" | "confirm" | "done" | "mismatch" | "err";

// Opt-in, experimental: copy the verified image straight onto the mounted drive.
// `bytes` may be null — e.g. custom firmware, which GitHub serves without CORS so
// the browser can't read it into memory. Then the user picks the .bin they just
// downloaded; we re-hash it here before writing, so the check still happens.
export function AutoFlash({ bytes, expectedSha, device }: { bytes?: Uint8Array | null; expectedSha?: string; device: string }) {
  const [state, setState] = useState<State>("ready");
  const [picked, setPicked] = useState<Uint8Array | null>(null);
  const [pickMsg, setPickMsg] = useState<ReactNode>(null);
  const [drive, setDrive] = useState("");
  const [err, setErr] = useState("");
  const [pending, setPending] = useState<{ dir: FileSystemDirectoryHandle; nameOk: boolean; scan: DriveScan } | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const source = bytes ?? picked;

  // Unsupported browsers: say so plainly and point at the manual steps.
  if (!autoflashSupported) {
    return (
      <div className="autoflash off">
        <div className="af-head">
          <Flask /> <b>Auto-copy</b> <span className="af-tag">experimental</span>
        </div>
        <p>
          Your browser can't write to the drive directly. Auto-copy works in{" "}
          <b>Chrome, Edge, Opera or Brave on desktop</b>. In Firefox or Safari, use the manual steps below.
        </p>
      </div>
    );
  }

  async function takePick(f: File) {
    setPickMsg(<StatusRow tone="dim">reading {f.name}…</StatusRow>);
    const b = new Uint8Array(await f.arrayBuffer());
    const got = await sha256hex(b);
    if (expectedSha && got !== expectedSha) {
      setPicked(null);
      setPickMsg(<StatusRow tone="bad" icon={<X />}>That file's hash doesn't match this firmware — wrong file?</StatusRow>);
      return;
    }
    setPicked(b);
    setPickMsg(<StatusRow tone="ok" icon={<Check />}>{f.name} — hash matches. Ready to copy.</StatusRow>);
  }

  async function finishWrite(dir: FileSystemDirectoryHandle) {
    if (!source) return;
    setState("working");
    setErr("");
    try {
      const r = await writeHandle(dir, source, expectedSha);
      setDrive(r.driveName);
      setState(r.verified === false ? "mismatch" : "done");
    } catch (e) {
      if (isAbort(e)) { setState("ready"); return; }
      setErr((e as Error).message || "Couldn't write to the drive.");
      setState("err");
    }
  }

  async function run() {
    if (!source) return;
    setState("working");
    setErr("");
    try {
      const dir = await pickDrive();
      const nameOk = driveNameLooksRight(dir.name, device);
      const scan = await scanDrive(dir);
      if (nameOk && !scan.busy) {
        await finishWrite(dir);
      } else {
        // Name is off, or the drive is full of other stuff — ask before writing.
        setPending({ dir, nameOk, scan });
        setState("confirm");
      }
    } catch (e) {
      if (isAbort(e)) { setState("ready"); return; } // user cancelled — not an error
      setErr((e as Error).message || "Couldn't write to the drive.");
      setState("err");
    }
  }

  return (
    <div className="autoflash">
      <div className="af-head">
        <Flask /> <b>Auto-copy to the drive</b> <span className="af-tag">experimental</span>
      </div>

      {(state === "ready" || state === "err") && (
        <>
          <p>
            Writes <span className="drive">{FLASH_NAME}</span> onto the drive for you, checks it's named{" "}
            <b>{device}</b> and looks empty, then reads the file back to verify it. First put the unit in update
            mode: <b>SD card out</b>, power on <b>holding [SHIFT]</b>, connect <b>USB</b>.
          </p>

          {!source && (
            <>
              <p className="note">
                Your browser can't read the download back from GitHub, so pick the <b>.bin you just downloaded</b> —
                it's re-checked here before anything is written.
              </p>
              <button className="btn btn-ghost" onClick={() => input.current?.click()}>
                <Upload /> Select the downloaded .bin
              </button>
              <input
                ref={input}
                type="file"
                accept=".bin,application/octet-stream"
                hidden
                onChange={(e) => { const f = e.target.files?.[0]; if (f) takePick(f); }}
              />
              {pickMsg && <div className="result" style={{ display: "block" }}>{pickMsg}</div>}
            </>
          )}

          {source && (
            <button className="btn btn-primary" onClick={run}>
              <DriveWrite /> Pick my {device} drive &amp; copy
            </button>
          )}

          {state === "err" && (
            <div className="result" style={{ display: "block" }}>
              <StatusRow tone="bad" icon={<X />}>{err} Use the manual steps below instead.</StatusRow>
            </div>
          )}
        </>
      )}

      {state === "working" && (
        <StatusRow tone="dim">
          Pick the drive named <b>{device}</b> and allow writing…
        </StatusRow>
      )}

      {state === "confirm" && pending && (
        <div className="af-done">
          <StatusRow tone="warn" icon={<Warn />}>
            “{pending.dir.name}” might not be your {device} update drive.
          </StatusRow>
          <ul className="af-reasons">
            {!pending.nameOk && (
              <li>
                It's named <b>{pending.dir.name}</b>, not {device}. On <b>Windows</b> a drive can show as a letter
                (like <b>E:</b>) — that's normal; otherwise double-check it.
              </li>
            )}
            {pending.scan.busy && (
              <li>
                It has {pending.scan.visible} item{pending.scan.visible === 1 ? "" : "s"} on it
                {pending.scan.dirs > 0 ? ", including folders" : ""}
                {pending.scan.names.length > 0 && <> ({pending.scan.names.join(", ")}…)</>} — a blank update
                volume is normally empty.
              </li>
            )}
          </ul>
          <p>Write only if you're sure this is the right drive.</p>
          <div className="af-btns">
            <button className="btn btn-danger" onClick={() => finishWrite(pending.dir)}>
              <DriveWrite /> Write {FLASH_NAME} here anyway
            </button>
            <button className="btn btn-ghost" onClick={() => { setPending(null); setState("ready"); }}>
              Cancel
            </button>
          </div>
        </div>
      )}

      {state === "done" && (
        <div className="af-done">
          <StatusRow tone="ok" icon={<Check />}>Written &amp; verified on “{drive}”. Hash matches.</StatusRow>
          <div className="recover">
            <Eject />
            <span>
              <b>Now eject the drive</b> in your operating system — no browser can do this for you — then
              disconnect USB and follow the unit's on-screen update. The file is safely on the drive either way.
            </span>
          </div>
        </div>
      )}

      {state === "mismatch" && (
        <div className="af-done">
          <StatusRow tone="bad" icon={<Warn />}>Written, but the read-back hash does NOT match.</StatusRow>
          <div className="recover bad">
            <Warn />
            <span>
              <b>Do not power the unit from this file.</b> The drive may be full or faulty — re-copy, or use the
              manual steps. Flashing a corrupt image can brick the unit.
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
