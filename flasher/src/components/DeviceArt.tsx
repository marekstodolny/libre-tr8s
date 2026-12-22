// Real line-art traces of each device (cropped to content, recolored to
// currentColor so they theme). Rendered at a shared unit scale so the TR-6S
// stays physically smaller than the TR-8S, as the source art is.
import tr8s from "../assets/tr8s.svg?raw";
import tr6s from "../assets/tr6s.svg?raw";

// cropped content widths, in the SVGs' shared coordinate units
const UNIT: Record<string, { raw: string; w: number }> = {
  tr8s: { raw: tr8s, w: 538 },
  tr6s: { raw: tr6s, w: 324.5 },
};
const SCALE = 0.49; // px per unit — TR-8S ≈ 264px wide, TR-6S ≈ 143px

export function DeviceArt({ device, active }: { device: string; active: boolean }) {
  const d = UNIT[device];
  if (!d) return null;
  return (
    <span
      className="device-art"
      style={{ width: d.w * SCALE, color: active ? "#1A2A4A" : "#AEB8CC" }}
      dangerouslySetInnerHTML={{ __html: d.raw }}
    />
  );
}
