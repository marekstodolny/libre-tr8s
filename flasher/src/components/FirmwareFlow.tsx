import { useState, type ReactNode } from "react";
import type { FirmwareTarget } from "../types";
import { sha256hex, downloadBytes } from "../lib/hash";
import { Stepper, Step, type StepState } from "./Stepper";
import { FlashGuide } from "./FlashGuide";
import { AutoFlash } from "./AutoFlash";
import { HashBox } from "./shared";
import { Check, Warn, Download } from "./icons";

export function FirmwareFlow({ t }: { t: FirmwareTarget }) {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [msg, setMsg] = useState<ReactNode>(null);
  const [bytes, setBytes] = useState<Uint8Array | null>(null);

  const s1: StepState = done ? "done" : "active";
  const s2: StepState = done ? "active" : "idle";

  async function get() {
    setBusy(true);
    setMsg(<div className="statusrow dim">verifying from GitHub…</div>);
    try {
      const r = await fetch(t.url);
      if (!r.ok) throw new Error("http " + r.status);
      const buf = new Uint8Array(await r.arrayBuffer());
      const got = await sha256hex(buf);
      if (t.sha256 && got !== t.sha256) throw new Error("hash mismatch — not downloading");
      downloadBytes(buf, t.version.replace(/[^\w.-]/g, "_") + ".bin");
      setBytes(buf);
      setMsg(<div className="statusrow ok"><Check /> Verified and downloaded — hash matches GitHub.</div>);
      setDone(true);
    } catch {
      // CORS/network: fall back to a direct GitHub download; user verifies by hand.
      setMsg(
        <>
          <div className="statusrow warn"><Warn /> Your browser blocked reading it back, so it downloaded straight from GitHub.</div>
          <div className="note">Auto-copy below re-checks the hash when you pick the file — or confirm it yourself:</div>
          <div className="hashbox"><span className="lab">run</span>shasum -a 256 &lt;file&gt; → compare to the expected hash above</div>
        </>,
      );
      const a = document.createElement("a");
      a.href = t.url;
      a.click();
      setDone(true);
    }
    setBusy(false);
  }

  return (
    <Stepper>
      <Step n={1} state={s1} title="Download & verify" hint="Pulled from GitHub Releases. We check the hash for you.">
        <button className="btn btn-primary" disabled={busy} onClick={get}>
          <Download /> Download {t.version}.bin
        </button>
        {msg && <div className="result" style={{ display: "block" }}>{msg}</div>}
        <HashBox label="Expected SHA-256" hash={t.sha256 || "—"} />
      </Step>
      <Step n={2} state={s2} title="Flash it">
        <AutoFlash bytes={bytes} expectedSha={t.sha256 || undefined} device={t.device} />
        <div className="manual-label">Or copy it yourself</div>
        <FlashGuide device={t.device} label={t.version + ".bin"} />
      </Step>
    </Stepper>
  );
}
