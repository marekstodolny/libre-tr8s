import type { ReactNode } from "react";
import { Check } from "./icons";

export type StepState = "idle" | "active" | "done";

export function Stepper({ children }: { children: ReactNode }) {
  return <div className="steps">{children}</div>;
}

export function Step({
  n,
  title,
  hint,
  state,
  children,
}: {
  n: number;
  title: ReactNode;
  hint?: ReactNode;
  state: StepState;
  children?: ReactNode;
}) {
  return (
    <section className="st" data-state={state}>
      <div className="st-rail">
        <span className="st-dot">{state === "done" ? <Check /> : n}</span>
        <span className="st-line" />
      </div>
      <div className="st-body">
        <h3>{title}</h3>
        {hint ? <p className="hint">{hint}</p> : null}
        <div className="st-slot">{children}</div>
      </div>
    </section>
  );
}
