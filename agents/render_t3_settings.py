"""Render the repo-local T3 settings.json from agents/t3/settings.json.in.

Fails closed: a wrapper path that is not an absolute, existing, executable
file is rejected, since T3 would otherwise fall back to an un-sandboxed opencode.
"""
import argparse
import json
import os
import sys
from pathlib import Path

DEFAULT_TEMPLATE = Path(__file__).resolve().parent / "t3" / "settings.json.in"


def _esc(value):
    return json.dumps(str(value))[1:-1]


def render(template_text, *, wrapper_path):
    wrapper_path = str(wrapper_path)
    if not os.path.isabs(wrapper_path):
        raise ValueError(f"wrapper path must be absolute: {wrapper_path!r}")
    if not os.path.isfile(wrapper_path) or not os.access(wrapper_path, os.X_OK):
        raise ValueError(f"wrapper is not an executable file: {wrapper_path!r}")
    text = template_text.replace("@WRAPPER@", _esc(wrapper_path))
    json.loads(text)  # must parse
    return text


def settings_dict(template_text=None, **kw):
    if template_text is None:
        template_text = DEFAULT_TEMPLATE.read_text()
    return json.loads(render(template_text, **kw))


def deep_merge(base, overlay):
    """Recursively merge overlay into base; overlay wins on scalar/list conflicts.

    Used to write our settings into T3's live userdata/settings.json without
    dropping keys T3 manages (other provider instances, UI prefs). Only dicts
    merge; a non-dict overlay value replaces the base value outright.
    """
    if not isinstance(base, dict) or not isinstance(overlay, dict):
        return overlay
    out = dict(base)
    for k, v in overlay.items():
        out[k] = deep_merge(base.get(k), v) if isinstance(v, dict) else v
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="render_t3_settings")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("render")
    p.add_argument("--wrapper", required=True)
    p.add_argument("--template", default=str(DEFAULT_TEMPLATE))
    p.add_argument("-o", "--output")
    p.add_argument("--merge", action="store_true",
                   help="deep-merge into an existing --output (T3 reads "
                        "userdata/settings.json, which it also writes; merging "
                        "keeps its keys and other provider instances)")
    a = ap.parse_args(argv)
    try:
        text = render(Path(a.template).read_text(), wrapper_path=a.wrapper)
        rendered = json.loads(text)
    except (ValueError, OSError) as e:
        print(f"render_t3_settings: {e}", file=sys.stderr)
        return 1
    if a.output and a.merge and os.path.exists(a.output):
        try:
            existing = json.loads(Path(a.output).read_text())
        except (ValueError, OSError) as e:
            print(f"render_t3_settings: cannot merge into {a.output}: {e}",
                  file=sys.stderr)
            return 1
        text = json.dumps(deep_merge(existing, rendered), indent=2) + "\n"
    if a.output:
        Path(a.output).parent.mkdir(parents=True, exist_ok=True)
        Path(a.output).write_text(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
