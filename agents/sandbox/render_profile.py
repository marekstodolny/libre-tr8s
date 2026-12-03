#!/usr/bin/env python3
"""Render the sandbox-exec (SBPL) blocklist profile for sandboxed workers.

Allow-by-default template + one DENY subpath stanza per excluded path.
Fails closed: a malformed path raises instead of emitting a rule that
would match nothing.
"""
import argparse
import os
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = os.path.join(HERE, "config.defaults.toml")
DEFAULT_TEMPLATE = os.path.join(HERE, "worker.sb.in")
PLACEHOLDER = "@DENY_RULES@"


def _load(path):
    with open(path, "rb") as f:
        return tomllib.load(f).get("sandbox", {})


def _expand(entry, home):
    if entry.startswith("~/"):
        entry = home.rstrip("/") + "/" + entry[2:]
    return os.path.normpath(entry)


def excluded_paths(home, config_path=None, repo_root=None):
    entries = list(_load(DEFAULTS).get("base_excluded", []))
    if config_path and os.path.exists(config_path):
        entries += list(_load(config_path).get("extra_excluded", []))
    # The repo's own secrets dir is ALWAYS denied, computed from the repo root so
    # the committed defaults stay machine-agnostic. local/crypto/ holds the boot-ROM
    # key and the decrypt/encrypt tooling (see CLAUDE.local.md); a worker — which has
    # network access under allow-default — must never read it. The worker still needs
    # artifacts/ (the firmware) and local/agents/ (the shared facts db), so this denies
    # local/crypto specifically, not all of local/.
    if repo_root:
        entries.append(os.path.join(repo_root, "local", "crypto"))
    out, seen = [], set()
    for e in entries:
        plain = _expand(e, home)
        if not os.path.isabs(plain):
            raise ValueError("excluded path is not absolute: %r" % e)
        if "~" in plain:
            raise ValueError("excluded path contains unexpanded '~': %r" % e)
        # The kernel sandbox matches the symlink-resolved path, so deny the
        # real target; also keep the literal path (belt and suspenders).
        for p in (os.path.realpath(plain), plain):
            if p not in seen:
                seen.add(p)
                out.append(p)
    return out


def deny_stanza(path):
    esc = path.replace("\\", "\\\\").replace('"', '\\"')
    return '(deny file-read* file-write* (subpath "%s"))' % esc


def render(template_text, paths):
    for p in paths:
        if not p.startswith("/"):
            raise ValueError("excluded path is not absolute: %r" % p)
        if "~" in p:
            raise ValueError("excluded path contains unexpanded '~': %r" % p)
    return template_text.replace(
        PLACEHOLDER, "\n".join(deny_stanza(p) for p in paths))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="render_profile")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("--home", required=True)
    r.add_argument("--config")
    r.add_argument("--repo-root",
                   help="repo root; its local/crypto is always denied")
    r.add_argument("--template", default=DEFAULT_TEMPLATE)
    r.add_argument("-o", "--output")
    a = ap.parse_args(argv)
    with open(a.template) as f:
        tmpl = f.read()
    text = render(tmpl, excluded_paths(a.home, a.config, a.repo_root))
    if a.output:
        with open(a.output, "w") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
