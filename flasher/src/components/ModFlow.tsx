import { useState, type ReactNode } from "react";
import type { ModTarget } from "../types";
import { sha256hex, fmtBytes, downloadBytes } from "../lib/hash";
import { isZip, extractFirmware } from "../lib/unzip";
import { applyBps } from "../lib/bps";
import { Stepper, Step, type StepState } from "./Stepper";
import { FlashGuide } from "./FlashGuide";
import { AutoFlash } from "./AutoFlash";
import { DropZone } from "./DropZone";
import { HashBox } from "./shared";
import { Check, X, Download } from "./icons";

export function ModFlow({ t }: { t: ModTarget }) {
  const base = t.base;
  const [userBytes, setUserBytes] = useState<Uint8Array | null>(null);
  const [resultBytes, setResultBytes] = useState<Uint8Array | null>(null);
  const [baseMsg, setBaseMsg] = useState<ReactNode>(null);
  const [patchMsg, setPatchMsg] = useState<ReactNode>(null);
  const [patching, setPatching] = useState(false);

  const s1: StepState = userBytes ? "done" : "active";
  const s2: StepState = resultBytes ? "done" : userBytes ? "active" : "idle";
  const s3: StepState = resultBytes ? "active" : "idle";

  function fail(node: ReactNode) {
    setUserBytes(null);
    setResultBytes(null);
    setPatchMsg(null);
    setBaseMsg(node);
  }

  async function takeBase(f: File) {
    setResultBytes(null);
    setPatchMsg(null);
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
        return fail(<div className="statusrow bad"><X /> {(e as Error).message}</div>);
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
      fail(
        <>
          {zipNode}
          <div className="statusrow bad"><X /> This isn't {base.device} v{base.version} firmware.</div>
          <HashBox label="expected" hash={base.sha256} />
          <HashBox label="got" hash={got} tone="bad" />
        </>,
      );
    }
  }

  async function patch() {
    if (!userBytes) return;
    setPatching(true);
    setPatchMsg(<div className="statusrow dim">patching…</div>);
    try {
      const pbytes = new Uint8Array(await (await fetch(t.mod.patch)).arrayBuffer());
      const target = applyBps(userBytes, pbytes);
      const got = await sha256hex(target);
      if (got !== t.mod.result_sha256) throw new Error("patched result didn't match expected hash");
      setResultBytes(target);
      setPatchMsg(
        <>
          <div className="statusrow ok"><Check /> Patched & verified.</div>
          <HashBox label="result SHA-256" hash={got} tone="ok" />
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
            Drop the Roland <b>{base.zip_name}</b> — or the <b>{base.inner_name || base.upload_name}</b> inside
            it — for your {base.device}. We unzip &amp; checksum it here.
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

      <Step n={2} state={s2} title="Patch in your browser" hint={<>Applies <b>{t.name}</b> and verifies the result hash.</>}>
        {userBytes && (
          <>
            <button className="btn btn-primary" disabled={patching || !!resultBytes} onClick={patch}>
              Patch firmware
            </button>
            {patchMsg && <div className="result" style={{ display: "block" }}>{patchMsg}</div>}
          </>
        )}
      </Step>

      <Step n={3} state={s3} title="Download & flash">
        {resultBytes && (
          <>
            <button className="btn btn-primary" onClick={() => downloadBytes(resultBytes, base.upload_name)}>
              <Download /> Download {base.upload_name}
            </button>
            <AutoFlash bytes={resultBytes} expectedSha={t.mod.result_sha256} device={base.device} />
            <div className="manual-label">Or copy it yourself</div>
            <FlashGuide device={base.device} label={base.upload_name} />
          </>
        )}
      </Step>
    </Stepper>
  );
}
