import type { ReactNode } from "react";

export function HashBox({ label, hash, tone }: { label: string; hash: string; tone?: "ok" | "bad" }) {
  return (
    <div className="hashbox">
      <span className="lab">{label}</span>
      <span className={tone ?? ""}>{hash}</span>
    </div>
  );
}

export function StatusRow({ tone, icon, children }: { tone: "ok" | "bad" | "warn" | "dim"; icon?: ReactNode; children: ReactNode }) {
  return (
    <div className={`statusrow ${tone}`}>
      {icon}
      <span>{children}</span>
    </div>
  );
}
