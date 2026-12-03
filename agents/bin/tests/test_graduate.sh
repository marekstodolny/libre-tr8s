#!/bin/sh
# Offline test for agents/bin/graduate: the success path and all four refusal paths.
# Uses scratch dbs, a fake tools dir, and a temp dest (never the real src/analysis),
# so it never stages, guards, or commits anything in the real tree.
set -eu
cd "$(dirname "$0")/../../.."

fail() { echo "FAIL: $1" >&2; exit 1; }
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

F="python3 -I agents/facts/facts.py"

# mkcand <db> <toolsdir> <name> <test_cmd> <uses>: register a scratch tool + N uses.
mkcand() {
  _db=$1; _td=$2; _name=$3; _tc=$4; _uses=$5
  mkdir -p "$_td/$_name"
  echo "print('ok')" > "$_td/$_name/run.py"
  $F --db "$_db" task add --title s --why s --kind explore --role explorer >/dev/null
  $F --db "$_db" tool add --name "$_name" --path "$_td/$_name/run.py" --usage u --test "$_tc" --status scratch >/dev/null
  _i=0
  while [ "$_i" -lt "$_uses" ]; do $F --db "$_db" tool use "$_name" >/dev/null; _i=$((_i + 1)); done
}

refused() {  # run graduate, assert non-zero exit
  if python3 agents/bin/graduate "$@" >/dev/null 2>&1; then return 1; fi
  return 0
}

# 1. Success: candidate (2 uses), test passes, guard clean.
D=$TMP/1/db; TD=$TMP/1/tools; DEST=$TMP/1/dest; mkdir -p "$TMP/1" "$DEST"
mkcand "$D" "$TD" okt true 2
python3 agents/bin/graduate okt --db "$D" --tools-dir "$TD" --dest "$DEST" --min-uses 2 >/dev/null \
  || fail "success: should graduate a clean, tested, used tool"
[ -f "$DEST/okt/run.py" ] || fail "success: graduated files not in dest"
if [ -e "$DEST/okt.staging" ]; then fail "success: staging dir left behind"; fi

# 2. Not a candidate: only 1 use.
D=$TMP/2/db; TD=$TMP/2/tools; DEST=$TMP/2/dest; mkdir -p "$TMP/2" "$DEST"
mkcand "$D" "$TD" few true 1
refused few --db "$D" --tools-dir "$TD" --dest "$DEST" --min-uses 2 || fail "non-candidate: should refuse"
if [ -e "$DEST/few" ]; then fail "non-candidate: left a dest"; fi

# 3. Test fails.
D=$TMP/3/db; TD=$TMP/3/tools; DEST=$TMP/3/dest; mkdir -p "$TMP/3" "$DEST"
mkcand "$D" "$TD" bad false 2
refused bad --db "$D" --tools-dir "$TD" --dest "$DEST" --min-uses 2 || fail "failing test: should refuse"
if [ -e "$DEST/bad" ]; then fail "failing test: left a dest"; fi
if [ -e "$DEST/bad.staging" ]; then fail "failing test: left staging"; fi

# 4. Destination already exists.
D=$TMP/4/db; TD=$TMP/4/tools; DEST=$TMP/4/dest; mkdir -p "$TMP/4" "$DEST/dupe"
mkcand "$D" "$TD" dupe true 2
refused dupe --db "$D" --tools-dir "$TD" --dest "$DEST" --min-uses 2 || fail "existing dest: should refuse"

# 5. Publishing guard refuses (a binary .bin blob in the tool dir -> HARD).
D=$TMP/5/db; TD=$TMP/5/tools; DEST=$TMP/5/dest; mkdir -p "$TMP/5" "$DEST"
mkcand "$D" "$TD" hard true 2
head -c 2048 /dev/urandom > "$TD/hard/blob.bin"
refused hard --db "$D" --tools-dir "$TD" --dest "$DEST" --min-uses 2 || fail "guard HARD: should refuse"
if [ -e "$DEST/hard" ]; then fail "guard HARD: left a dest"; fi
if [ -e "$DEST/hard.staging" ]; then fail "guard HARD: left staging"; fi

# 6. Empty tool dir: the guard would get zero paths and scan repo-staged files instead,
#    so graduation must refuse rather than pass a never-guarded tool.
D=$TMP/6/db; TD=$TMP/6/tools; DEST=$TMP/6/dest; mkdir -p "$TMP/6" "$TD/empty" "$DEST"
$F --db "$D" task add --title s --why s --kind explore --role explorer >/dev/null
$F --db "$D" tool add --name empty --path "$TD/empty" --usage u --test true --status scratch >/dev/null
$F --db "$D" tool use empty >/dev/null; $F --db "$D" tool use empty >/dev/null
refused empty --db "$D" --tools-dir "$TD" --dest "$DEST" --min-uses 2 || fail "empty tool dir: should refuse"
if [ -e "$DEST/empty" ]; then fail "empty tool dir: left a dest"; fi
if [ -e "$DEST/empty.staging" ]; then fail "empty tool dir: left staging"; fi

echo "graduate checks OK (6/6)"
