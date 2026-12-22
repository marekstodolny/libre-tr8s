import { DotGrid, Lock, Docs, Github, ExternalLink } from "./icons";
import { DOCS_HTML, REPO_HTML, ISSUES_HTML } from "../lib/data";

const EXT = { target: "_blank", rel: "noopener noreferrer" } as const;

export function Header() {
  return (
    <>
      <header className="top">
        <div className="top-in">
          <span className="wordmark">
            <DotGrid className="dotgrid" />
            <b>libre-tr8s</b>
            <span className="sub">firmware &amp; mod flasher</span>
          </span>
          <span className="trust">
            <Lock className="lock" />
            Runs in your browser — nothing is uploaded
          </span>
        </div>
      </header>
      <nav className="menubar">
        <div className="menubar-in">
          <a className="menuitem" href={DOCS_HTML} {...EXT}><Docs /> Docs</a>
          <a className="menuitem" href={REPO_HTML} {...EXT}><Github /> GitHub</a>
          <a className="menuitem" href={ISSUES_HTML} {...EXT}><ExternalLink /> Issues</a>
        </div>
      </nav>
    </>
  );
}

export function Footer() {
  return (
    <footer className="foot">
      <p>
        <b>libre-tr8s</b> — community Right-to-Repair project. Independent; not affiliated with or endorsed
        by Roland. Custom firmware is free and open. Mods patch firmware <b>you already own</b>, on your own
        machine. Flashing can brick a device — keep the stock update file to recover.
      </p>
      <div className="foot-links">
        <a href={DOCS_HTML} {...EXT}><Docs /> Documentation</a>
        <a href={REPO_HTML} {...EXT}><Github /> Source on GitHub</a>
        <a href={ISSUES_HTML} {...EXT}><ExternalLink /> Report an issue</a>
      </div>
    </footer>
  );
}
