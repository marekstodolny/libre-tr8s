"""Render the sandboxed worker's OpenCode config (opencode.json).

DeepSeek is the model; the REA MCP server is the only tool server. No
provider block and no API key are written: the sandbox wrapper supplies
DEEPSEEK_API_KEY via the environment. Fails closed on malformed input.
"""
import argparse
import json
import sys
import tomllib
from pathlib import Path

DEFAULT_MODEL = "deepseek/deepseek-flash"


def config_dict(*, rea_command, rea_env, model, instructions=("AGENTS.md",)):
    if (not isinstance(rea_command, (list, tuple)) or not rea_command
            or not all(isinstance(c, str) and c for c in rea_command)):
        raise ValueError("rea command must be a non-empty list of non-empty strings")
    if not isinstance(rea_env, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in rea_env.items()):
        raise ValueError("rea env must be a table of string values")
    if not isinstance(model, str) or not model:
        raise ValueError("model must be a non-empty string")
    return {
        "$schema": "https://opencode.ai/config.json",
        "model": model,
        "instructions": list(instructions),
        "mcp": {"servers": {"rea": {
            "type": "local",
            "command": list(rea_command),
            "environment": dict(rea_env),
            "disabled": False,
        }}},
    }


def load_rea(config_path):
    with open(config_path, "rb") as f:
        cfg = tomllib.load(f)
    rea = cfg.get("rea")
    if not isinstance(rea, dict) or "command" not in rea:
        raise ValueError("config has no [rea] section with a command")
    cmd = rea["command"]
    if (not isinstance(cmd, list) or not cmd
            or not all(isinstance(c, str) and c for c in cmd)):
        raise ValueError("[rea].command must be a non-empty list of strings")
    env = rea.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(v, str) for v in env.values()):
        raise ValueError("[rea.env] must be a table of strings")
    return list(cmd), dict(env)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="render_opencode_config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("render")
    p.add_argument("--config", required=True)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("-o", "--output")
    a = ap.parse_args(argv)
    try:
        cmd, env = load_rea(a.config)
        text = json.dumps(config_dict(rea_command=cmd, rea_env=env, model=a.model), indent=2) + "\n"
        json.loads(text)
    except (ValueError, OSError, tomllib.TOMLDecodeError) as e:
        print(f"render_opencode_config: {e}", file=sys.stderr)
        return 1
    if a.output:
        Path(a.output).write_text(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
