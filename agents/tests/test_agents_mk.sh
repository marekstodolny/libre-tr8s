#!/bin/sh
# Offline test of agents/agents.mk. Never starts the T3 server or contacts any
# provider. agents-setup registers a T3 project in a THROWAWAY T3_HOME (no shared
# state, no network); every scenario overrides both AGENTS_HOME (repo-local state)
# and T3_HOME (the external home T3 reads userdata/settings.json + workflows from).
set -eu
cd "$(dirname "$0")/../.."
T=$(mktemp -d)   # AGENTS_HOME for the good scenario
TT=$(mktemp -d)  # T3_HOME for the good scenario
trap 'rm -rf "$T" "$TT"' EXIT INT TERM
fail() { echo "FAIL: $*" >&2; exit 1; }
cc() { make agents-config-check AGENTS_HOME="$1" T3_HOME="$2" >/dev/null 2>&1; }

make agents-setup AGENTS_HOME="$T" T3_HOME="$TT" >"$T/setup.log" 2>&1 || { cat "$T/setup.log"; fail "agents-setup"; }
S="$TT/userdata/settings.json"
[ -f "$S" ] || fail "settings.json not rendered at userdata/"
python3 -I -c 'import json,sys; json.load(open(sys.argv[1]))' "$S" || fail "settings.json invalid"
grep -q "BLOCKTEST: PASS" "$T/setup.log" || fail "blocktest did not pass in setup"
[ -f "$T/facts.db" ] || fail "facts.db not created"
[ -L "$TT/workflows/queue.ts" ] || fail "queue.ts not symlinked into T3 workflows dir"
[ -s "$TT/project-id" ] || fail "project-id not written"
# Settings merge must set the opencode instance live (driver + enabled), not just config.
python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1]))["providerInstances"]["opencode"]; assert d.get("driver")=="opencode" and d.get("enabled") is True, d' "$S" || fail "opencode instance not enabled in merged settings"

cc "$T" "$TT" || fail "config-check on rendered file"
[ -f "$T/opencode/opencode.json" ] || fail "opencode.json not rendered"

# Worker gate (opencode.json): a good config passes; each mutation must flip it to FAIL.
# Settings stay the valid $TT ones so only the worker-check is exercised.
W=$(mktemp -d)
mkdir -p "$W/opencode"
cat >"$W/config.toml" <<'TOML'
[rea]
command = ["node", "/cache/_npx/0123456789abcdef0123456789abcdef0123456789abcdef/rea.js", "mcp"]
TOML
python3 -I agents/render_opencode_config.py render --config "$W/config.toml" -o "$W/opencode/opencode.json" || fail "worker render"
cc "$W" "$TT" || fail "worker gate rejected hex path in REA command"
cp "$W/opencode/opencode.json" "$W/good.json"
mut() { # name python-statement-on-d
  cp "$W/good.json" "$W/opencode/opencode.json"
  python3 -I -c '
import json,sys
p=sys.argv[1]; d=json.load(open(p)); exec(sys.argv[2]); json.dump(d,open(p,"w"))' "$W/opencode/opencode.json" "$2"
  if cc "$W" "$TT"; then fail "worker gate accepted: $1"; fi
}
cc "$W" "$TT" || fail "positive control: good worker config rejected"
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

# The guard must bite on a bad binaryPath in settings. Craft a bad settings file at a
# throwaway T3_HOME's userdata/, keep AGENTS_HOME=$T (valid opencode.json) so only the
# settings-check fails.
M=$(mktemp -d)
trap 'rm -rf "$T" "$TT" "$M"' EXIT INT TERM
mkdir -p "$M/ne/userdata" "$M/wr/userdata"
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
json.dump(d,open(sys.argv[2],"w"))' "$S" "$M/ne/userdata/settings.json" "$M/notexec"
if cc "$T" "$M/ne"; then fail "config-check accepted non-executable binaryPath"; fi

# Executable but wrong binaryPath (not the sandbox wrapper) must be rejected too.
python3 -I -c '
import json,sys
d=json.load(open(sys.argv[1]))
d["providerInstances"]["opencode"]["config"]["binaryPath"]="/bin/sh"
json.dump(d,open(sys.argv[2],"w"))' "$S" "$M/wr/userdata/settings.json"
if cc "$T" "$M/wr"; then fail "config-check accepted executable non-wrapper binaryPath"; fi

out=$(make agents-status AGENTS_HOME="$T" T3_HOME="$TT" T3_PORT=1 2>&1) || fail "agents-status exit"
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
