import { DeviceArt } from "./DeviceArt";
import { Arrow, Sparkle, Contribute } from "./icons";
import { Window } from "./Window";

export interface Device {
  id: string;
  name: string;
  tracks: number;
  status: "available" | "contribute";
  blurb: string;
  href?: string;
}

export const DEVICES: Device[] = [
  { id: "tr8s", name: "TR-8S", tracks: 8, status: "available", blurb: "8-voice rhythm performer" },
  {
    id: "tr6s",
    name: "TR-6S",
    tracks: 6,
    status: "contribute",
    blurb: "6-voice compact performer",
    href: "https://github.com/marekstodolny/libre-tr8s/issues/12",
  },
];

export function DevicePicker({ onSelect }: { onSelect: (d: Device) => void }) {
  return (
    <div className="view">
      <Window title="choose_device" icon={<Sparkle size={12} />}>
        <p className="lede">Pick the hardware you're flashing.</p>
        <div className="devices">
          {DEVICES.map((d) => {
            const available = d.status === "available";
            const inner = (
              <>
                <div className="device-bar">
                  <span>{d.id}.hw</span>
                  <span className="win-ctrl" aria-hidden="true">
                    <i className="min" /><i className="max" /><i className="close" />
                  </span>
                </div>
                <div className="device-art-wrap">
                  <DeviceArt device={d.id} active={true} />
                </div>
                <div className="device-foot">
                  <div className="device-name">
                    <h3>{d.name}</h3>
                    <span className={"badge " + (available ? "badge-open" : "badge-help")}>
                      {available ? "available" : "help wanted"}
                    </span>
                  </div>
                  <p>{available ? d.blurb : `${d.blurb} — not supported yet. Know the hardware? Help add it.`}</p>
                  {available ? (
                    <span className="device-go">Choose {d.name} <Arrow /></span>
                  ) : (
                    <span className="device-go contribute"><Contribute /> Contribute on GitHub</span>
                  )}
                </div>
              </>
            );
            return available ? (
              <button key={d.id} className="device-card" onClick={() => onSelect(d)}>
                {inner}
              </button>
            ) : (
              <a key={d.id} className="device-card contribute-card" href={d.href} target="_blank" rel="noopener noreferrer">
                {inner}
              </a>
            );
          })}
        </div>
      </Window>
    </div>
  );
}
