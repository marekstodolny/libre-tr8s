import { Warn } from "./icons";

export function FlashGuide({ device, label }: { device: string; label: string }) {
  return (
    <div>
      <ol className="guide">
        <li>Take the <b>SD card out</b> of the {device}.</li>
        <li>Power on while <b>holding [SHIFT]</b> to enter USB-update mode.</li>
        <li>Connect by <b>USB</b>. A drive named <span className="drive">{device}</span> appears.</li>
        <li>Copy <b>{label}</b> onto that drive — the file must be named <span className="drive">TR8S_UP.BIN</span>.</li>
        <li><b>Eject</b> the drive, then follow the unit's on-screen update prompt.</li>
      </ol>
      <div className="recover">
        <Warn />
        <span>
          If anything looks wrong, flash the <b>stock update</b> the same way to recover. The browser
          can't eject the drive for you — that step is yours, by design.
        </span>
      </div>
    </div>
  );
}
