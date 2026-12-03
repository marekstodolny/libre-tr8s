#!/bin/sh
# Wrapper test: stub exec target captures argv + env; no real sandbox/OpenCode.
set -u
here=$(cd "$(dirname "$0")" && pwd)
wrapper="$here/../opencode-worker"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fail=0
check() { if [ "$2" = "$3" ]; then :; else echo "FAIL: $1: expected [$2] got [$3]"; fail=1; fi; }

cat > "$tmp/stub" <<STUB
#!/bin/sh
{
  echo "ARGV:\$*"
  echo "DO_NOT_TRACK=\$DO_NOT_TRACK"
  echo "OPENCODE_CONFIG=\$OPENCODE_CONFIG"
  echo "XDG_CONFIG_HOME=\$XDG_CONFIG_HOME"
  echo "XDG_DATA_HOME=\$XDG_DATA_HOME"
  echo "XDG_STATE_HOME=\$XDG_STATE_HOME"
  echo "XDG_CACHE_HOME=\$XDG_CACHE_HOME"
  echo "DEEPSEEK_API_KEY=\$DEEPSEEK_API_KEY"
} > "$tmp/capture"
STUB
chmod +x "$tmp/stub"

AH="$tmp/agents"
printf 'api_key = "sk-synthetic-test"\n\n[providers.x]\napi_key = "other"\n' > "$tmp/key.toml"

AGENTS_HOME="$AH" DEEPSEEK_CONFIG="$tmp/key.toml" OPENCODE_WORKER_EXEC="$tmp/stub" \
  sh "$wrapper" --foo || { echo "FAIL: wrapper exited non-zero"; fail=1; }

cap="$tmp/capture"
[ -f "$cap" ] || { echo "FAIL: no capture"; exit 1; }
check argv "ARGV:-f $AH/worker.sb opencode --foo" "$(grep '^ARGV:' "$cap")"
check DO_NOT_TRACK "DO_NOT_TRACK=1" "$(grep '^DO_NOT_TRACK=' "$cap")"
check OPENCODE_CONFIG "OPENCODE_CONFIG=$AH/opencode/opencode.json" "$(grep '^OPENCODE_CONFIG=' "$cap")"
for p in config data state cache; do
  u=$(echo $p | tr a-z A-Z)
  check "XDG_${u}_HOME" "XDG_${u}_HOME=$AH/opencode/$p" "$(grep "^XDG_${u}_HOME=" "$cap")"
done
check DEEPSEEK_API_KEY "DEEPSEEK_API_KEY=sk-synthetic-test" "$(grep '^DEEPSEEK_API_KEY=' "$cap")"
[ -f "$AH/worker.sb" ] || { echo "FAIL: worker.sb missing"; fail=1; }
check worker.sb-first-line "(version 1)" "$(head -n 1 "$AH/worker.sb" 2>/dev/null)"

# key-missing paths: nothing launched, no profile rendered (fresh AGENTS_HOME)
: > "$tmp/empty.toml"
printf 'api_key = ""\n' > "$tmp/emptykey.toml"
printf 'api_key = "   "\n' > "$tmp/blankkey.toml"
n=0
for cfg in "$tmp/absent.toml" "$tmp/empty.toml" "$tmp/emptykey.toml" "$tmp/blankkey.toml"; do
  n=$((n+1))
  AH2="$tmp/agents-missing-$n"
  rm -f "$cap"
  AGENTS_HOME="$AH2" DEEPSEEK_CONFIG="$cfg" OPENCODE_WORKER_EXEC="$tmp/stub" \
    sh "$wrapper" --foo 2>"$tmp/err"
  rc=$?
  [ "$rc" -ne 0 ] || { echo "FAIL: exit 0 for $cfg"; fail=1; }
  [ ! -e "$cap" ] || { echo "FAIL: launched despite missing key ($cfg)"; fail=1; }
  [ ! -e "$AH2/worker.sb" ] || { echo "FAIL: profile rendered despite missing key ($cfg)"; fail=1; }
  grep -q "no DeepSeek API key in $cfg" "$tmp/err" || { echo "FAIL: message for $cfg"; fail=1; }
done

if [ "$fail" -eq 0 ]; then echo "WRAPPER TEST: PASS"; else echo "WRAPPER TEST: FAIL"; exit 1; fi
