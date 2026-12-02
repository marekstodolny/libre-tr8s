#!/bin/sh
# artifacts.sh — check/list/add BYO artifacts recorded in artifacts/MANIFEST.
# Manifest: tab-separated, '#' comments, fields:
#   kind  id  path  sha256  essential|-  from|-  info      (all non-empty; '-' = none)
# path is relative to artifacts/. Override the dir with ARTIFACTS_DIR (used by tests).
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ARTIFACTS_DIR=${ARTIFACTS_DIR:-$ROOT/artifacts}
MANIFEST=$ARTIFACTS_DIR/MANIFEST
TAB=$(printf '\t')

die() { echo "artifacts: $*" >&2; exit 1; }

hash_file() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"
  elif command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"
  elif command -v openssl >/dev/null 2>&1; then openssl dgst -sha256 "$1" | sed 's/^.*= //'
  else die "no sha256 tool found (need shasum, sha256sum or openssl)"; fi | cut -d' ' -f1
}

# true if manifest has a row of the given kind and id
has_id() { awk -F'\t' -v k="$1" -v i="$2" '$1==k && $2==i {f=1} END{exit !f}' "$MANIFEST"; }
# true if manifest lists the given relative path
has_path() { P="$1" awk -F'\t' '$3==ENVIRON["P"] {f=1} END{exit !f}' "$MANIFEST"; }

cmd_check() {
  if [ ! -f "$MANIFEST" ]; then echo "note: no manifest at $MANIFEST"; return 0; fi
  fails=0; n=0
  while IFS=$TAB read -r kind id path sha essential from info; do
    n=$((n+1))
    case "$kind" in ''|'#'*) continue;; esac
    case "$info" in *"$TAB"*) info=;; esac
    if [ -z "$info" ] || { [ "$kind" != src ] && [ "$kind" != out ]; } \
       || { [ "$essential" != essential ] && [ "$essential" != - ]; }; then
      echo "FAIL line $n: malformed row (need 7 non-empty tab-separated fields; use '-' for none)"
      fails=$((fails+1)); continue
    fi
    file="$ARTIFACTS_DIR/$path"
    if [ "$kind" = out ] && ! has_id src "$from"; then
      echo "FAIL $id: 'from' id '$from' is not a src id"; fails=$((fails+1)); continue
    fi
    if [ ! -f "$file" ]; then
      if [ "$kind" = src ] && [ "$essential" = essential ]; then
        echo "FAIL $id: missing essential $path — get it from: $info"; fails=$((fails+1))
      elif [ "$kind" = src ]; then
        echo "note $id: optional $path not present ($info)"
      fi
      continue
    fi
    got=$(hash_file "$file")
    if [ "$got" != "$sha" ]; then
      if [ "$kind" = src ]; then echo "FAIL $id: $path sha256 mismatch"; fails=$((fails+1))
      else echo "warn $id: $path sha256 differs from manifest (toolchain may differ)"; fi
    fi
  done < "$MANIFEST"
  for d in src out; do
    [ -d "$ARTIFACTS_DIR/$d" ] || continue
    find "$ARTIFACTS_DIR/$d" -type f | while IFS= read -r f; do
      rel=${f#"$ARTIFACTS_DIR"/}
      has_path "$rel" || echo "note: unlisted file $rel"
    done
  done
  [ "$fails" = 0 ]
}

case "$1" in
  check) shift; cmd_check "$@";;
  *) echo "usage: artifacts.sh check|list|add" >&2; exit 1;;
esac
