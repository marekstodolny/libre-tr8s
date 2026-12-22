import type { ReactNode } from "react";

// OS-style window: pink title bar with [_][□][X] controls + scanline, white body.
export function Window({
  title,
  icon,
  children,
  bodyClass,
}: {
  title: ReactNode;
  icon?: ReactNode;
  children: ReactNode;
  bodyClass?: string;
}) {
  return (
    <section className="win">
      <div className="win-bar">
        <span className="win-title">
          {icon}
          {title}
        </span>
        <span className="win-ctrl" aria-hidden="true">
          <i className="min" />
          <i className="max" />
          <i className="close" />
        </span>
      </div>
      <div className={"win-body" + (bodyClass ? " " + bodyClass : "")}>{children}</div>
    </section>
  );
}
