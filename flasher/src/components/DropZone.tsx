import { useRef, useState, type ReactNode } from "react";

export function DropZone({
  title,
  sub,
  onFile,
  accept = ".zip,.bin,application/zip,application/octet-stream",
}: {
  title: ReactNode;
  sub: ReactNode;
  onFile: (f: File) => void;
  accept?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [hot, setHot] = useState(false);
  const stop = (e: React.DragEvent) => e.preventDefault();
  return (
    <>
      <div
        className={"drop" + (hot ? " hot" : "")}
        onClick={() => input.current?.click()}
        onDragEnter={(e) => { stop(e); setHot(true); }}
        onDragOver={(e) => { stop(e); setHot(true); }}
        onDragLeave={(e) => { stop(e); setHot(false); }}
        onDrop={(e) => { stop(e); setHot(false); const f = e.dataTransfer.files[0]; if (f) onFile(f); }}
      >
        <div className="big">{title}</div>
        <div className="small">{sub}</div>
      </div>
      <input
        ref={input}
        type="file"
        accept={accept}
        hidden
        onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); }}
      />
    </>
  );
}
