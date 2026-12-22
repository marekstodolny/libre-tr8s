import { useEffect, useRef, useState } from "react";
import type { Catalog as CatalogData, FirmwareTarget, ModTarget, CustomPatchTarget, Target } from "./types";
import { loadFirmware, loadCatalog } from "./lib/data";
import { Header, Footer } from "./components/chrome";
import { Catalog } from "./components/Catalog";
import { DevicePicker, DEVICES, type Device } from "./components/DevicePicker";
import { Summary } from "./components/Summary";
import { FirmwareFlow } from "./components/FirmwareFlow";
import { ModFlow } from "./components/ModFlow";
import { CustomPatchFlow } from "./components/CustomPatchFlow";
import { Window } from "./components/Window";
import { Back, Sparkle } from "./components/icons";

type View =
  | { kind: "device" }
  | { kind: "catalog"; device: Device }
  | { kind: "flow"; device: Device; target: Target };

function buildMods(cat: CatalogData | null): ModTarget[] {
  if (!cat) return [];
  const bases = Object.fromEntries(cat.bases.map((b) => [b.id, b]));
  return cat.mods
    .filter((m) => bases[m.base])
    .map((m) => {
      const base = bases[m.base];
      return { type: "mod", id: m.id, name: m.name, version: m.version, device: base.device, desc: m.summary, mod: m, base };
    });
}

// A bring-your-own-patch entry for a device, built from its stock base.
function buildCustomPatch(cat: CatalogData | null, deviceName: string): CustomPatchTarget | null {
  const base = cat?.bases.find((b) => b.device === deviceName);
  if (!base) return null;
  return {
    type: "custom",
    id: "custom-" + base.id,
    name: "Bring your own patch",
    version: `v${base.version}`,
    device: base.device,
    desc: `Apply your own .bps patch — from any source — onto a verified ${base.device} v${base.version}.`,
    base,
  };
}

export default function App() {
  const [firmware, setFirmware] = useState<FirmwareTarget[]>([]);
  const [firmwareError, setFirmwareError] = useState(false);
  const [firmwareLoading, setFirmwareLoading] = useState(true);
  const [catalog, setCatalog] = useState<CatalogData | null>(null);
  const [view, setView] = useState<View>({ kind: "device" });
  const deepLinked = useRef(false);

  const mods = buildMods(catalog);

  useEffect(() => {
    loadFirmware()
      .then((f) => setFirmware(f))
      .catch(() => setFirmwareError(true))
      .finally(() => setFirmwareLoading(false));
    loadCatalog()
      .then((c) => setCatalog(c))
      .catch(() => setCatalog({ bases: [], mods: [] }));
  }, []);

  // Shareable deep-link: ?open=fw / ?open=mod, applied once when data is ready.
  useEffect(() => {
    if (deepLinked.current || firmwareLoading || catalog === null) return;
    const open = new URLSearchParams(location.search).get("open");
    const device = DEVICES[0];
    if (open === "fw" && firmware[0]) { setView({ kind: "flow", device, target: firmware[0] }); deepLinked.current = true; }
    else if (open === "mod" && mods[0]) { setView({ kind: "flow", device, target: mods[0] }); deepLinked.current = true; }
    else if (open === "custom") {
      const c = buildCustomPatch(catalog, device.name);
      if (c) { setView({ kind: "flow", device, target: c }); deepLinked.current = true; }
    }
  }, [firmwareLoading, catalog, firmware, mods]);

  function openTarget(device: Device, target: Target) {
    scrollTo({ top: 0 });
    setView({ kind: "flow", device, target });
  }

  return (
    <>
      <Header />
      <main aria-live="polite">
        <Sparkle className="sparkle" size={22} style={{ top: 8, right: 14 }} />
        <Sparkle className="sparkle" size={14} style={{ top: 120, left: -2, animationDelay: "1.1s" }} />
        {view.kind === "device" ? (
          <DevicePicker onSelect={(d) => { scrollTo({ top: 0 }); setView({ kind: "catalog", device: d }); }} />
        ) : view.kind === "catalog" ? (
          <Catalog
            device={view.device}
            firmware={firmware}
            firmwareError={firmwareError}
            firmwareLoading={firmwareLoading}
            mods={mods}
            customPatch={buildCustomPatch(catalog, view.device.name)}
            onOpen={(t) => openTarget(view.device, t)}
            onBack={() => setView({ kind: "device" })}
          />
        ) : (
          <div className="view">
            <button className="back" onClick={() => setView({ kind: "catalog", device: view.device })}>
              <Back /> {view.device.name} targets
            </button>
            <div className="flow">
              <Window title="target.nfo" icon={<Sparkle size={12} />}>
                <Summary t={view.target} />
              </Window>
              <Window
                title={view.target.type === "firmware" ? "flash_wizard.exe" : "patch_wizard.exe"}
                icon={<Sparkle size={12} />}
              >
                {view.target.type === "firmware" ? (
                  <FirmwareFlow t={view.target} />
                ) : view.target.type === "mod" ? (
                  <ModFlow t={view.target} />
                ) : (
                  <CustomPatchFlow t={view.target} />
                )}
              </Window>
            </div>
          </div>
        )}
      </main>
      <Footer />
    </>
  );
}
