#!/bin/sh
# Real-enforcement proof: render a profile over synthetic dirs and use
# sandbox-exec to show excluded paths are denied and allowed paths readable.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)

if ! command -v sandbox-exec >/dev/null 2>&1; then
    echo "BLOCKTEST: SKIP (NOT PROVEN — sandbox-exec unavailable)"
    exit 2
fi

# sandbox-exec matches resolved paths: /var/... must be given as /private/var/...
WORK=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$WORK"' EXIT

mkdir -p "$WORK/excluded/sub" "$WORK/allowed" "$WORK/home"
printf 'TOPSECRET' > "$WORK/excluded/secret.txt"
printf 'DEEP' > "$WORK/excluded/sub/deep.txt"
printf 'OK' > "$WORK/allowed/ok.txt"
# Synthetic repo root: --repo-root must always deny <root>/local/crypto while
# leaving the rest of local/ (e.g. local/agents, the shared facts db) readable.
mkdir -p "$WORK/repo/local/crypto/key" "$WORK/repo/local/agents"
printf 'KEYBYTES' > "$WORK/repo/local/crypto/key/entry.bin"
printf 'DBOK' > "$WORK/repo/local/agents/facts.txt"
mkdir -p "$WORK/excluded_real"
printf 'SECRET' > "$WORK/excluded_real/secret.txt"
ln -s "$WORK/excluded_real" "$WORK/excluded_link"
printf 'FILESECRET' > "$WORK/excluded_file.txt"
printf '[sandbox]\nextra_excluded = ["%s/excluded", "%s/excluded_link", "%s/excluded_file.txt"]\n' "$WORK" "$WORK" "$WORK" > "$WORK/local.toml"

PROFILE="$WORK/worker.sb"
python3 -I "$HERE/render_profile.py" render --home "$WORK/home" \
    --config "$WORK/local.toml" --repo-root "$WORK/repo" -o "$PROFILE"

FAILED=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; FAILED=$((FAILED + 1)); }

# expect_deny <label> <cmd...>: command must exit non-zero under the sandbox.
expect_deny() {
    label=$1; shift
    rc=0
    sandbox-exec -f "$PROFILE" "$@" >/dev/null 2>&1 || rc=$?
    if [ "$rc" -ne 0 ]; then pass "$label (denied, rc=$rc)"; else fail "$label (was NOT denied)"; fi
}

# expect_allow <label> <expected-stdout> <cmd...>: must exit 0 with that output.
expect_allow() {
    label=$1; want=$2; shift 2
    rc=0
    out=$(sandbox-exec -f "$PROFILE" "$@" 2>/dev/null) || rc=$?
    if [ "$rc" -eq 0 ] && [ "$out" = "$want" ]; then
        pass "$label (allowed)"
    else
        fail "$label (rc=$rc, output='$out')"
    fi
}

expect_deny  "read excluded/secret.txt" /bin/cat "$WORK/excluded/secret.txt"
expect_deny  "read nested excluded/sub/deep.txt" /bin/cat "$WORK/excluded/sub/deep.txt"
expect_deny  "write into excluded/" /bin/sh -c 'echo x > "$1/w.txt"' sh "$WORK/excluded"
expect_deny  "read via symlink excluded_link/secret.txt" /bin/cat "$WORK/excluded_link/secret.txt"
expect_deny  "read symlink target excluded_real/secret.txt" /bin/cat "$WORK/excluded_real/secret.txt"
expect_deny  "read excluded FILE excluded_file.txt" /bin/cat "$WORK/excluded_file.txt"
expect_allow "read allowed/ok.txt" OK /bin/cat "$WORK/allowed/ok.txt"
expect_deny  "read repo local/crypto key (--repo-root)" /bin/cat "$WORK/repo/local/crypto/key/entry.bin"
expect_allow "read repo local/agents (not denied)" DBOK /bin/cat "$WORK/repo/local/agents/facts.txt"

if [ "$FAILED" -eq 0 ]; then
    echo "BLOCKTEST: PASS"
    exit 0
fi
echo "BLOCKTEST: FAIL ($FAILED assertion(s) failed)"
exit 1
