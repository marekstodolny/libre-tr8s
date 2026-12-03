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
  case "$v" in task|fact|review|search|show|subject|lead|tool|lint|digest|triage|export) ;; *) fail "verb not allowed: $v";; esac
done
for bad in 'facts add' 'facts leads' ; do
  grep -n -e "$bad" AGENTS.md agents/roles/*.md && fail "invented verb: $bad"
done
for sub in "task add" "fact add" "lead add" "lead claim" "lead close" "lead list" "tool add" "tool find" "tool use" "tool candidates"; do
  grep -q -e "$sub" AGENTS.md || fail "AGENTS.md does not mention '$sub'"
done

# test_agents_md_references_db_via_env
grep -q '"\$FACTS_DB"' AGENTS.md || fail "AGENTS.md must use \"\$FACTS_DB\""
grep -n -e 'facts\.db' -e 'local/agents/facts' AGENTS.md agents/roles/*.md && fail "literal facts.db path"
grep -n -E -e '--db +[^"$ ]' AGENTS.md agents/roles/*.md && fail "--db with a literal path"

# AGENTS.md teaches the reply contract.
for k in summary facts leads dead_ends tools budget question handoff \
  subject kind body evidence confidence fw_version tags relates_to local_only \
  command tool input_file input_checksum output_digest excerpt \
  why_interesting cheapest_next_test priority parent_lead cost_estimate_usd turns_used status \
  reply.schema.json; do
  grep -q -e "$k" AGENTS.md || fail "AGENTS.md missing reply term: $k"
done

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
