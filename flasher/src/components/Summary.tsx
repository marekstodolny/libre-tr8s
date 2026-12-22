import type { Target } from "../types";
import { fmtBytes } from "../lib/hash";
import { Shield, Warn } from "./icons";

export function Summary({ t }: { t: Target }) {
  const open = t.type === "firmware";
  const custom = t.type === "custom";
  const rows: [string, React.ReactNode][] =
    t.type === "firmware"
      ? [
          ["Device", t.device],
          ["Version", t.version],
          ["Size", fmtBytes(t.size)],
          ["Expected SHA-256", <span className="mono" style={{ wordBreak: "break-all" }}>{t.sha256 || "—"}</span>],
        ]
      : t.type === "custom"
        ? [
            ["Device", t.base.device],
            ["Requires", `${t.base.device} firmware v${t.base.version}`],
            ["You provide", `your firmware + a .bps patch`],
            ["Source", "anyone — not from the catalog"],
          ]
        : [
            ["Device", t.base.device],
            ["Mod version", t.version],
            ["Requires", `${t.base.device} firmware v${t.base.version}`],
            ["You provide", t.base.zip_name || t.base.upload_name],
          ];
  const badge = open ? "100% open firmware" : custom ? "custom patch · untrusted source" : "mod · bring your own firmware";
  return (
    <aside className="summary">
      <span className={"badge " + (open ? "badge-open" : custom ? "badge-help" : "badge-mod")}>{badge}</span>
      <h2>{t.name}</h2>
      <p className="where">
        {open ? "Complete, standalone firmware — no Roland files needed." : t.desc}
      </p>
      {rows.map(([k, v]) => (
        <div className="kv" key={k}>
          <span className="k">{k}</span>
          <span className="v">{v}</span>
        </div>
      ))}
      <div className={custom ? "safe caution" : "safe"}>
        {custom ? <Warn /> : <Shield />}
        <span>
          {open
            ? "Open-source build. Download goes straight from GitHub to you."
            : custom
              ? "We prove the patch was built for your firmware and isn't corrupt — we can't vouch for what it does. Trust the source before you flash."
              : "Your firmware never leaves this page. The patch only overlays community-authored bytes."}
        </span>
      </div>
    </aside>
  );
}
