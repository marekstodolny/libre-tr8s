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


def render(template_text, *, wrapper_path, workflows_dir, agents_home):
    wrapper_path = str(wrapper_path)
    if not os.path.isabs(wrapper_path):
        raise ValueError(f"wrapper path must be absolute: {wrapper_path!r}")
    if not os.path.isfile(wrapper_path) or not os.access(wrapper_path, os.X_OK):
        raise ValueError(f"wrapper is not an executable file: {wrapper_path!r}")
    text = (template_text
            .replace("@WRAPPER@", _esc(wrapper_path))
            .replace("@WORKFLOWS@", _esc(workflows_dir))
            .replace("@AGENTS_HOME@", _esc(agents_home)))
    json.loads(text)  # must parse
    return text


def settings_dict(template_text=None, **kw):
    if template_text is None:
        template_text = DEFAULT_TEMPLATE.read_text()
    return json.loads(render(template_text, **kw))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="render_t3_settings")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("render")
    p.add_argument("--wrapper", required=True)
    p.add_argument("--workflows", required=True)
    p.add_argument("--agents-home", required=True)
    p.add_argument("--template", default=str(DEFAULT_TEMPLATE))
    p.add_argument("-o", "--output")
    a = ap.parse_args(argv)
    try:
        text = render(Path(a.template).read_text(), wrapper_path=a.wrapper,
                      workflows_dir=a.workflows, agents_home=a.agents_home)
        json.loads(text)
    except (ValueError, OSError) as e:
        print(f"render_t3_settings: {e}", file=sys.stderr)
        return 1
    if a.output:
        Path(a.output).write_text(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
