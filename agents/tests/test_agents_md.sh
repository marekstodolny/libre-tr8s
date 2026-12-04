#!/bin/sh
# Offline test of AGENTS.md and agents/roles/*.md (worker rulebook + briefs).
set -eu
cd "$(dirname "$0")/../.."
fail() { echo "FAIL: $*" >&2; exit 1; }

FILES="AGENTS.md agents/roles/explorer.md agents/roles/analyst.md agents/roles/crosscheck.md"
for f in $FILES; do [ -f "$f" ] || fail "missing $f"; done

# test_agents_md_clean_room: no machine paths, keys, decompiler/firmware markers.
for f in $FILES; do
  grep -n -e '/Users/' -e '~/\.' -e '\.npm/_npx' "$f" && fail "$f: machine-specific path"
  grep -n -E 'BEGIN [A-Z ]*PRIVATE KEY|FUN_[0-9a-f]{4,}|DAT_[0-9a-f]{4,}|undefined[0-9]?[ (]' "$f" && fail "$f: guard marker"
  grep -n -E '[0-9a-fA-F]{48,}' "$f" && fail "$f: long hex run"
  grep -n -i 'co-authored-by' "$f" && fail "$f: attribution line"
done

# test_agents_md_facts_commands_exist: every `facts <verb>` named is a real verb.
HELP=$(python3 -I agents/facts/facts.py --help 2>&1)
VERBS=$(grep -o -E 'facts\.py --db "\$FACTS_DB" [a-z]+|`facts [a-z]+' AGENTS.md agents/roles/*.md \
  | sed -E 's/.*(facts\.py --db "\$FACTS_DB"|`facts) //' | sort -u)
[ -n "$VERBS" ] || fail "no facts verbs found in AGENTS.md"
for v in $VERBS; do
  echo "$HELP" | grep -q -w -e "$v" || fail "unknown facts verb: $v"
  case "$v" in task|fact|review|search|show|subject|lead|tool|symbol|lint|digest|triage|export) ;; *) fail "verb not allowed: $v";; esac
done
for bad in 'facts add' 'facts leads' ; do
  grep -n -e "$bad" AGENTS.md agents/roles/*.md && fail "invented verb: $bad"
done
for sub in "task add" "fact add" "lead add" "lead claim" "lead close" "lead list" "tool add" "tool find" "tool use" "tool candidates"; do
  grep -q -e "$sub" AGENTS.md || fail "AGENTS.md does not mention '$sub'"
done

# Sub-verbs: every `facts <verb> <subverb>` must be a real sub-verb.
for pair in $(grep -o -E 'facts (lead|tool|task|fact|symbol) [a-z]+' AGENTS.md agents/roles/*.md | sed -E 's/^[^:]*://; s/^facts //; s/ /:/' | sort -u); do
  v=${pair%%:*}; sv=${pair#*:}
  case "$v:$sv" in
    lead:add|lead:claim|lead:close|lead:list|tool:add|tool:find|tool:use|tool:candidates|task:add|fact:add|symbol:observe|symbol:resolve|symbol:list) ;;
    *) fail "unknown sub-verb: facts $v $sv";;
  esac
  python3 -I agents/facts/facts.py --db x "$v" "$sv" -h >/dev/null 2>&1 || fail "CLI rejects: facts $v $sv"
done

# test_agents_md_references_db_via_env
grep -q '"\$FACTS_DB"' AGENTS.md || fail "AGENTS.md must use \"\$FACTS_DB\""
grep -n -e 'facts\.db' -e 'local/agents/facts' AGENTS.md agents/roles/*.md && fail "literal facts.db path"
grep -n -E -e '--db +[^"$ ]' AGENTS.md agents/roles/*.md && fail "--db with a literal path"

# AGENTS.md teaches the reply contract: top-level keys derived from the schema.
KEYS=$(python3 -I -c '
import json,sys
d=json.load(open("agents/schemas/reply.schema.json"))
print(" ".join(sorted(set(d["required"])|{"question","handoff"}|set(d["properties"]))))')
[ -n "$KEYS" ] || fail "could not derive schema keys"
CONTRACT=$(sed -n '/^## Reply contract/,/^## Boundaries/p' AGENTS.md)
for k in $KEYS; do
  echo "$CONTRACT" | grep -q -e "\`$k\`" || fail "reply contract section missing schema key: $k"
done
grep -q 'reply.schema.json' AGENTS.md || fail "AGENTS.md must cite reply.schema.json"
grep -q 'source of truth' AGENTS.md || fail "AGENTS.md must call the schema the source of truth"
# Item fields too (from the schema's item definitions where present).
python3 -I - "$CONTRACT" <<'PY' || fail "item field drift between schema and AGENTS.md"
import json,sys,re
d=json.load(open("agents/schemas/reply.schema.json"))
c=sys.argv[1]
def items(s):
    if "items" in s: s=s["items"]
    if "$ref" in s: s=d
    return s
names=set()
def walk(n):
    if isinstance(n,dict):
        for k,v in n.get("properties",{}).items():
            names.add(k); walk(v)
        for k in ("items",): 
            if k in n: walk(n[k])
        for k in ("$defs","definitions"):
            for v in n.get(k,{}).values(): walk(v)
walk(d)
miss=[n for n in sorted(names) if "`%s`"%n not in c]
if miss: print("missing:",miss); sys.exit(1)
PY

# test_briefs_exist: each brief names its deliverables and defers to AGENTS.md.
for f in agents/roles/*.md; do
  grep -q 'AGENTS.md' "$f" || fail "$f: must point at AGENTS.md"
  grep -q 'roles.toml' "$f" || fail "$f: must cite roles.toml budget"
  [ "$(wc -l <"$f")" -le 45 ] || fail "$f: too long"
done
for k in leads dead_ends handoff tools; do grep -q -e "$k" agents/roles/explorer.md || fail "explorer missing $k"; done
for k in facts evidence; do grep -q -e "$k" agents/roles/analyst.md || fail "analyst missing $k"; done
grep -q -i 'blind' agents/roles/crosscheck.md || fail "crosscheck missing blind"
grep -q -i 're-derive' agents/roles/crosscheck.md || fail "crosscheck missing re-derive"

echo PASS
