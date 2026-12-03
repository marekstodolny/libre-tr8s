#!/bin/sh
# Offline test of agents/agents.mk. Never starts T3 or contacts any provider.
set -eu
cd "$(dirname "$0")/../.."
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT INT TERM
fail() { echo "FAIL: $*" >&2; exit 1; }

make agents-setup AGENTS_HOME="$T" >"$T/setup.log" 2>&1 || { cat "$T/setup.log"; fail "agents-setup"; }
[ -f "$T/t3/settings.json" ] || fail "settings.json not rendered"
python3 -I -c 'import json,sys; json.load(open(sys.argv[1]))' "$T/t3/settings.json" || fail "settings.json invalid"
grep -q "BLOCKTEST: PASS" "$T/setup.log" || fail "blocktest did not pass in setup"
[ -f "$T/facts.db" ] || fail "facts.db not created"

make agents-config-check AGENTS_HOME="$T" >/dev/null 2>&1 || fail "config-check on rendered file"

[ -f "$T/opencode/opencode.json" ] || fail "opencode.json not rendered"
# Gate must not reject a REA command whose path contains a long hex run.
W=$(mktemp -d)
mkdir -p "$W/t3" "$W/opencode"
cp "$T/t3/settings.json" "$W/t3/settings.json"
cat >"$W/config.toml" <<'TOML'
[rea]
command = ["node", "/cache/_npx/0123456789abcdef0123456789abcdef0123456789abcdef/rea.js", "mcp"]
TOML
python3 -I agents/render_opencode_config.py render --config "$W/config.toml" -o "$W/opencode/opencode.json" || fail "worker render"
make agents-config-check AGENTS_HOME="$W" >/dev/null 2>&1 || fail "worker gate rejected hex path in REA command"
# Gate branches: each mutation of the good config must flip the gate to FAIL.
mut() { # name python-statement-on-d
  cp "$W/good.json" "$W/opencode/opencode.json"
  python3 -I -c '
import json,sys
p=sys.argv[1]; d=json.load(open(p)); exec(sys.argv[2]); json.dump(d,open(p,"w"))' "$W/opencode/opencode.json" "$2"
  if make agents-config-check AGENTS_HOME="$W" >/dev/null 2>&1; then fail "worker gate accepted: $1"; fi
}
cp "$W/opencode/opencode.json" "$W/good.json"
make agents-config-check AGENTS_HOME="$W" >/dev/null 2>&1 || fail "positive control: good worker config rejected"
mut apiKey 'd["provider"]={"deepseek":{"options":{"apiKey":"x"}}}'
mut api_key 'd["x"]={"api_key":"x"}'
mut sk-token 'd["mcp"]["servers"]["rea"]["environment"]={"K":"sk-abcdefghijklmnop"}'
mut embedded-sk 'd["mcp"]["servers"]["rea"]["command"].append("--key=sk-abcdefghijklmnop")'
mut bearer-sk 'd["mcp"]["servers"]["rea"]["environment"]={"H":"Bearer sk-abcdefghijklmnop"}'
mut hex-token 'd["mcp"]["servers"]["rea"]["environment"]={"K":"0123456789abcdef0123456789abcdef01234567"}'
mut no-rea 'del d["mcp"]["servers"]["rea"]'
mut disabled 'd["mcp"]["servers"]["rea"]["disabled"]=True'
mut empty-model 'd["model"]=""'
mut abs-instr 'd["instructions"]=["/etc/x"]'
mut tilde-instr 'd["instructions"]=["~/x"]'
mut dotdot-instr 'd["instructions"]=["../x"]'
rm -rf "$W"

# The guard must bite: point binaryPath at a non-executable file.
M=$(mktemp -d)
trap 'rm -rf "$T" "$M"' EXIT INT TERM
mkdir -p "$M/t3"
: >"$M/notexec"; chmod 644 "$M/notexec"
python3 -I -c '
import json,sys
d=json.load(open(sys.argv[1]))
def sub(o):
    if isinstance(o,dict):
        for k,v in o.items():
            if k=="binaryPath": o[k]=sys.argv[3]
            else: sub(v)
    elif isinstance(o,list):
        for v in o: sub(v)
sub(d)
json.dump(d,open(sys.argv[2],"w"))' "$T/t3/settings.json" "$M/t3/settings.json" "$M/notexec"
if make agents-config-check AGENTS_HOME="$M" >/dev/null 2>&1; then fail "config-check accepted non-executable binaryPath"; fi

# Executable but wrong binaryPath (not the sandbox wrapper) must be rejected too.
mkdir -p "$M/w/t3"
python3 -I -c '
import json,sys
d=json.load(open(sys.argv[1]))
d["providerInstances"]["opencode"]["config"]["binaryPath"]="/bin/sh"
json.dump(d,open(sys.argv[2],"w"))' "$T/t3/settings.json" "$M/w/t3/settings.json"
if make agents-config-check AGENTS_HOME="$M/w" >/dev/null 2>&1; then fail "config-check accepted executable non-wrapper binaryPath"; fi

out=$(make agents-status AGENTS_HOME="$T" T3_PORT=1 2>&1) || fail "agents-status exit"
echo "$out" | grep -q "down" || fail "agents-status did not say down: $out"

make facts-leads AGENTS_HOME="$T" ARGS="--status proposed" >/dev/null 2>&1 || fail "facts-leads"

# Default goal must stay the root Makefile's own (docs-image), not an agents target.
if make -n 2>/dev/null | grep -q render_t3_settings; then fail "bare make runs agents-setup"; fi

# Guards. Patterns are built so this file does not match its own greps.
U="agents-"; U1="${U}up"; U2="${U}ui"
if grep -nE "^[^#]*(make|\\\$\(MAKE\))[[:space:]]+($U1|$U2)([[:space:]]|\$)" "$0" | grep -v 'grep'; then
  fail "test invokes owner-run target"
fi
if grep -nE '(^|[^$(A-Za-z_./-])t3 ' agents/agents.mk | grep -vE '^[0-9]+:(T3 +:=|NO_TRACK|#|##)' | grep -v 'command -v'; then
  fail "bare t3 call in agents.mk"
fi
echo "PASS: test_agents_mk"
