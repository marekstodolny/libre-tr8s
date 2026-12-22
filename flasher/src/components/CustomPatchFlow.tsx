import { useState, type ReactNode } from "react";
import type { CustomPatchTarget } from "../types";
import { sha256hex, fmtBytes, downloadBytes } from "../lib/hash";
import { isZip, extractFirmware } from "../lib/unzip";
import { applyBps } from "../lib/bps";
import { Stepper, Step, type StepState } from "./Stepper";
import { FlashGuide } from "./FlashGuide";
import { AutoFlash } from "./AutoFlash";
import { DropZone } from "./DropZone";
import { HashBox } from "./shared";
import { Check, X, Warn } from "./icons";

export function CustomPatchFlow({ t }: { t: CustomPatchTarget }) {
  const base = t.base;
  const [userBytes, setUserBytes] = useState<Uint8Array | null>(null);
  const [resultBytes, setResultBytes] = useState<Uint8Array | null>(null);
  const [resultSha, setResultSha] = useState("");
  const [baseMsg, setBaseMsg] = useState<ReactNode>(null);
  const [patchMsg, setPatchMsg] = useState<ReactNode>(null);
  const [patching, setPatching] = useState(false);

  const s1: StepState = userBytes ? "done" : "active";
  const s2: StepState = resultBytes ? "done" : userBytes ? "active" : "idle";
  const s3: StepState = resultBytes ? "active" : "idle";

  function resetResult() {
    setResultBytes(null);
    setResultSha("");
    setPatchMsg(null);
  }

  function failBase(node: ReactNode) {
    setUserBytes(null);
    resetResult();
    setBaseMsg(node);
  }

  // Verify the user's firmware against the stock base (same check as a catalog mod).
  async function takeBase(f: File) {
    resetResult();
    setBaseMsg(<div className="statusrow dim">reading {f.name}…</div>);
    let bytes: Uint8Array = new Uint8Array(await f.arrayBuffer());
    let zipNode: ReactNode = null;

    if (isZip(bytes) || f.name.toLowerCase().endsWith(".zip")) {
      const zipSha = await sha256hex(bytes);
      const known = !!base.zip_sha256 && zipSha === base.zip_sha256;
      try {
        const x = await extractFirmware(bytes, base.inner_name);
        bytes = x.bytes;
        zipNode = (
          <>
            <div className={`statusrow ${known ? "ok" : "dim"}`}>
              {known ? <Check /> : null}
              {known ? "recognized Roland archive" : "archive — checking what's inside"}
            </div>
            <HashBox label="zip SHA-256" hash={zipSha} tone={known ? "ok" : undefined} />
            <div className="note">extracted {x.name} · {fmtBytes(x.bytes.length)}</div>
          </>
        );
      } catch (e) {
        return failBase(<div className="statusrow bad"><X /> {(e as Error).message}</div>);
      }
    }

    const got = await sha256hex(bytes);
    if (got === base.sha256) {
      setUserBytes(bytes);
      setBaseMsg(
        <>
          {zipNode}
          <div className="statusrow ok"><Check /> Verified — genuine {base.device} v{base.version} firmware.</div>
          <HashBox label="firmware SHA-256" hash={got} tone="ok" />
        </>,
      );
    } else {
      failBase(
        <>
          {zipNode}
          <div className="statusrow bad"><X /> This isn't {base.device} v{base.version} firmware.</div>
          <HashBox label="expected" hash={base.sha256} />
          <HashBox label="got" hash={got} tone="bad" />
        </>,
      );
    }
  }

  // Apply the user-supplied .bps. applyBps enforces: patch not corrupt, built for
  // THIS firmware (source CRC), and the output matches the patch author's target CRC.
  async function takePatch(f: File) {
    if (!userBytes) return;
    resetResult();
    setPatching(true);
    setPatchMsg(<div className="statusrow dim">applying {f.name}…</div>);
    try {
      const pbytes = new Uint8Array(await f.arrayBuffer());
      const out = applyBps(userBytes, pbytes);
      const sha = await sha256hex(out);
      setResultBytes(out);
      setResultSha(sha);
      setPatchMsg(
        <>
          <div className="statusrow ok">
            <Check /> Built for your firmware, applied. Produces a {fmtBytes(out.length)} image; the patch's own CRCs check out.
          </div>
          <HashBox label="result SHA-256" hash={sha} tone="ok" />
          <div className="recover bad">
            <Warn />
            <span>
              <b>This patch came from outside the catalog.</b> These checks prove it was built for your firmware and
              isn't corrupt — they can't tell what it does. Flash it only if you trust whoever made it, and compare
              the hash above to the one they published. A bad patch can brick the unit; keep the stock update to recover.
            </span>
          </div>
        </>,
      );
    } catch (e) {
      setPatchMsg(<div className="statusrow bad"><X /> {(e as Error).message}</div>);
    }
    setPatching(false);
  }

  return (
    <Stepper>
      <Step
        n={1}
        state={s1}
        title="Provide your firmware"
        hint={
          <>
            Drop the Roland <b>{base.zip_name}</b> — or the <b>{base.inner_name || base.upload_name}</b> inside it —
            for your {base.device}. The patch is applied onto this, so it must be genuine v{base.version}.
            {base.source_url && (
              <>
                {" "}Don't have it?{" "}
                <a href={base.source_url} target="_blank" rel="noopener noreferrer">
                  Download it from Roland ↗
                </a>
              </>
            )}
          </>
        }
      >
        <DropZone
          title={<>Drop the <b>.zip</b> or <b>.bin</b>, or <b>click to choose</b></>}
          sub="nothing leaves your machine"
          onFile={takeBase}
        />
        {baseMsg && <div className="result" style={{ display: "block" }}>{baseMsg}</div>}
      </Step>

      <Step
        n={2}
        state={s2}
        title="Apply your patch"
        hint={<>A <b>.bps</b> patch for {base.device} v{base.version}, from any source. It's checked against your firmware, then applied here.</>}
      >
        {userBytes && (
          <>
            <DropZone
              title={<>Drop the <b>.bps</b> patch, or <b>click to choose</b></>}
              sub="from anyone — nothing leaves your machine"
              accept=".bps,application/octet-stream"
              onFile={takePatch}
            />
            {patching && !patchMsg && <div className="statusrow dim">applying…</div>}
            {patchMsg && <div className="result" style={{ display: "block" }}>{patchMsg}</div>}
          </>
        )}
      </Step>

      <Step n={3} state={s3} title="Download & flash">
        {resultBytes && (
          <>
            <button className="btn btn-primary" onClick={() => downloadBytes(resultBytes, base.upload_name)}>
              Download {base.upload_name}
            </button>
            <AutoFlash bytes={resultBytes} expectedSha={resultSha} device={base.device} />
            <div className="manual-label">Or copy it yourself</div>
            <FlashGuide device={base.device} label={base.upload_name} />
          </>
        )}
      </Step>
    </Stepper>
  );
}
