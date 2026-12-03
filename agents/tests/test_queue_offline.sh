#!/bin/sh
# Offline gate for the Plan 4b queue runner. Everything here runs without the live T3
# server or any paid provider: it validates the workflow source, the one-off script, and
# the exact facts-CLI contract the (untyped) workflow depends on. The live stack is
# owner-run (see docs/superpowers/plans/2026-12-03-queue-runner.md, "Owner-run live checklist").
set -eu
cd "$(dirname "$0")/../.."

QT=agents/workflows/queue.ts
RT=agents/bin/run-task

fail() { echo "FAIL: $1" >&2; exit 1; }

# 1. Workflow source: erasable TS + valid ESM after type-strip.
node agents/tests/tscheck.mjs "$QT" || fail "queue.ts offline TS check"

# 2. run-task: valid shell, and a no-arg call must refuse (non-zero).
sh -n "$RT" || fail "run-task failed sh -n"
if "$RT" >/dev/null 2>&1; then fail "run-task with no args should exit non-zero"; fi

# 3. Structural asserts on the workflow (it is never type-checked, so pin the shape).
need() { grep -q "$1" "$QT" || fail "queue.ts missing: $2"; }
need '= T3;'                       "destructure helpers from the T3 global"
need '"explore-lead"'             "explore-lead workflow name"
need '"dispatch"'                 "dispatch workflow name"
[ "$(grep -c 'workflow(' "$QT")" -ge 2 ] || fail "expected >= 2 workflow() definitions"
need 'concurrency: 3'             "explore-lead concurrency 3"
need 'every("5 minutes")'         "dispatch 5-minute trigger"
need 'baseRef: "main"'            "worktree baseRef local main (origin is deliberately stale)"
need 'instanceId: "opencode"'     "sandboxed opencode instance"
need 'deepseek/deepseek-flash'    "explorer model id"
need 'process.env.FACTS_DB'       "FACTS_DB from the server env"
grep -qE 'from +"effect"' "$QT" && fail "queue.ts must NOT import from \"effect\" (use the Effect/Schema globals)" || true

# Clean-room: no machine paths or key-shaped tokens in any committed file here.
for f in "$QT" "$RT" agents/tests/tscheck.mjs; do
  grep -qE '/Users/|\bsk-[A-Za-z0-9_]{12,}' "$f" && fail "clean-room: machine path or key-shaped token in $f" || true
done

# 4. The real behavioral gate: every facts-CLI string the workflow emits, end to end.
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
DB="$TMP/facts.db"
P() { python3 -I agents/facts/facts.py --db "$DB" "$@"; }

SEED=$(P task add --title seed --why seed --kind explore --role explorer | tr -d '[:space:]')
echo "$SEED" | grep -qE '^T-[0-9]{4}$' || fail "task add did not print a T-NNNN id (got '$SEED')"

P lead add --title "probe region" --why entropy --test "run parser" --priority 5 --status ready >/dev/null
CLAIM=$(P lead claim --limit 3 --daily-cap 10 --json)
echo "$CLAIM" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); assert len(d)==1 and d[0]["status"]=="claimed", d' \
  || fail "lead claim --json did not return one claimed lead"
LID=$(echo "$CLAIM" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')

TID=$(P task add --title "explore probe region" --why entropy --kind explore --role explorer \
      --provider opencode --model deepseek-flash --territory "$LID" | tr -d '[:space:]')

REPLY='{"summary":"s","facts":[{"subject":"fmt.header","kind":"finding","body":"4-byte magic at 0","evidence":{"command":"xxd -l4 f","excerpt":"TR8S"},"confidence":"medium","tags":["fmt"]}],"leads":[{"title":"next region","why_interesting":"w","cheapest_next_test":"t","priority":4}],"dead_ends":[],"tools":[],"budget":{"turns_used":3,"status":"ok"},"question":null,"handoff":null}'
printf '%s' "$REPLY" | P ingest --task "$TID" --role explorer --provider opencode --model deepseek-flash --reply - >/dev/null \
  || fail "ingest reply (the explore-lead ingest step)"
P task update "$TID" --thread "t3://thread/abc" >/dev/null || fail "task update --thread (set-thread step)"
P lint --task "$TID" >/dev/null                          || fail "lint --task (lint step)"
P lead close "$LID" --status done >/dev/null             || fail "lead close --status done (close step)"

# Daily cap gate: at/over cap, claim returns nothing.
P lead add --title l2 --why w --test t --priority 5 --status ready >/dev/null
CAPPED=$(P lead claim --limit 3 --daily-cap 10 --spend-today 10 --json)
[ "$CAPPED" = "[]" ] || fail "cap gate: expected [] when spend>=cap, got '$CAPPED'"

# 5. The facts unit suite still passes.
python3 -I -m unittest discover -s agents/facts/tests >/dev/null 2>&1 || fail "facts unit suite"

echo "queue offline checks OK"
