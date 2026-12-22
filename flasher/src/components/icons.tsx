// Functional icons: Lucide (per Y2K skill — real icons, never emoji), re-exported
// under the names the app already uses so nothing downstream changes.
import {
  Check as LCheck,
  X as LX,
  Download as LDownload,
  ArrowRight,
  ArrowLeft,
  ShieldCheck,
  AlertTriangle,
  Lock as LLock,
  GitBranch,
  BookOpen,
  ExternalLink as LExternalLink,
  HeartHandshake,
  FlaskConical,
  HardDriveDownload,
  Eject as LEject,
  Usb as LUsb,
  Info as LInfo,
  Upload as LUpload,
} from "lucide-react";

type P = { className?: string };

export const Check = LCheck;
export const X = LX;
export const Download = LDownload;
export const Arrow = ArrowRight;
export const Back = ArrowLeft;
export const Shield = ShieldCheck;
export const Warn = AlertTriangle;
export const Lock = LLock;
export const Github = GitBranch;
export const Docs = BookOpen;
export const ExternalLink = LExternalLink;
export const Contribute = HeartHandshake;
export const Flask = FlaskConical;
export const DriveWrite = HardDriveDownload;
export const Eject = LEject;
export const Usb = LUsb;
export const Info = LInfo;
export const Upload = LUpload;

// Hand-coded pixel logo — a little CRT/monitor mark with sparkle-pink dots.
export const DotGrid = ({ className }: P) => (
  <svg className={className} viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
    <circle cx="2.5" cy="2.5" r="1.5" /><circle cx="8" cy="2.5" r="1.5" /><circle cx="13.5" cy="2.5" r="1.5" fill="#FF3D9A" />
    <circle cx="2.5" cy="8" r="1.5" /><circle cx="8" cy="8" r="1.5" fill="#FF3D9A" /><circle cx="13.5" cy="8" r="1.5" />
    <circle cx="2.5" cy="13.5" r="1.5" fill="#FF3D9A" /><circle cx="8" cy="13.5" r="1.5" /><circle cx="13.5" cy="13.5" r="1.5" />
  </svg>
);

// Decorative 4-pointed sparkle star — two crossing concave diamonds, hand-coded.
export const Sparkle = ({ className, size = 20, style }: P & { size?: number; style?: React.CSSProperties }) => (
  <svg className={className} style={style} width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M12 0c1.2 7 3.8 9.6 12 10.8-8.2 1.2-10.8 3.8-12 10.8-1.2-7-3.8-9.6-12-10.8C8.2 9.6 10.8 7 12 0z" />
  </svg>
);
