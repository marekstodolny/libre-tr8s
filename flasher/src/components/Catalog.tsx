import { useState, type ReactNode } from "react";
import type { FirmwareTarget, ModTarget, CustomPatchTarget, Target } from "../types";
import { RELEASES_HTML } from "../lib/data";
import { TargetCard } from "./TargetCard";
import { Back, Sparkle } from "./icons";
import { Window } from "./Window";
import type { Device } from "./DevicePicker";

type Tab = "firmware" | "mods";

function Empty({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="empty" style={{ gridColumn: "1/-1" }}>
      <h3>{title}</h3>
      <div>{children}</div>
    </div>
  );
}

export function Catalog({
  device,
  firmware,
  firmwareError,
  firmwareLoading,
  mods,
  customPatch,
  onOpen,
  onBack,
}: {
  device: Device;
  firmware: FirmwareTarget[];
  firmwareError: boolean;
  firmwareLoading: boolean;
  mods: ModTarget[];
  customPatch: CustomPatchTarget | null;
  onOpen: (t: Target) => void;
  onBack: () => void;
}) {
  const [tab, setTab] = useState<Tab>("firmware");

  const seg = (id: Tab, label: string, count: number) => (
    <button className={"seg" + (tab === id ? " active" : "")} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>
      {label}
      <span className="count">{count}</span>
    </button>
  );

  return (
    <div className="view">
      <button className="back" onClick={onBack}>
        <Back /> Devices
      </button>
      <Window title={`flash · ${device.name}`} icon={<Sparkle size={12} />}>
        <p className="lede">
          Pick ready-made open firmware, or patch a mod onto firmware you already own. Everything —
          unzip, checksum, patch — runs here in your browser.
        </p>
        <div className="segmented" role="tablist">
          {seg("firmware", "Custom firmware", firmware.length)}
          {seg("mods", "Mods", mods.length + (customPatch ? 1 : 0))}
        </div>

        <div className="grid">
        {tab === "firmware" ? (
          firmwareLoading ? (
            <>
              <div className="skel" /><div className="skel" /><div className="skel" />
            </>
          ) : firmwareError ? (
            <Empty title="Couldn't reach GitHub Releases">
              Check your connection, or browse the{" "}
              <a href={RELEASES_HTML} target="_blank" rel="noopener noreferrer">releases page ↗</a> directly.
            </Empty>
          ) : firmware.length === 0 ? (
            <Empty title="No firmware builds yet">
              Open-firmware releases will appear here. See the{" "}
              <a href={RELEASES_HTML} target="_blank" rel="noopener noreferrer">releases page ↗</a>.
            </Empty>
          ) : (
            firmware.map((t) => <TargetCard key={t.id} t={t} onOpen={onOpen} />)
          )
        ) : mods.length === 0 && !customPatch ? (
          <Empty title="No mods yet">Community mod patches will be listed here.</Empty>
        ) : (
          <>
            {mods.map((t) => <TargetCard key={t.id} t={t} onOpen={onOpen} />)}
            {customPatch && <TargetCard key={customPatch.id} t={customPatch} onOpen={onOpen} />}
          </>
        )}
        </div>
      </Window>
    </div>
  );
}
