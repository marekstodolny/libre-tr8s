import { Fragment } from "react";
import type { Target } from "../types";
import { fmtBytes } from "../lib/hash";
import { Arrow } from "./icons";

export function TargetCard({ t, onOpen }: { t: Target; onOpen: (t: Target) => void }) {
  const open = t.type === "firmware";
  const custom = t.type === "custom";
  const meta =
    t.type === "firmware"
      ? [t.device, fmtBytes(t.size), t.sha256 ? "sha " + t.sha256.slice(0, 8) + "…" : null]
      : [`base: ${t.base.device} v${t.base.version}`];
  return (
    <article className="card">
      <div className="card-top">
        <span className={"badge " + (open ? "badge-open" : custom ? "badge-help" : "badge-mod")}>
          {open ? "100% open" : custom ? "advanced" : "needs your firmware"}
        </span>
        <span className="ver mono">{t.version}</span>
      </div>
      <h3>{t.name}</h3>
      <p className="desc">{t.desc}</p>
      <div className="meta">
        {meta.filter(Boolean).map((x, i) => (
          <Fragment key={i}>
            {i > 0 && <span className="d" />}
            <span>{x}</span>
          </Fragment>
        ))}
      </div>
      <button className="btn btn-primary" onClick={() => onOpen(t)}>
        {open ? "Flash" : custom ? "Bring your own" : "Patch"} <Arrow />
      </button>
    </article>
  );
}
