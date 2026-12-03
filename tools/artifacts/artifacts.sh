#!/bin/sh
# artifacts.sh — check/list/add BYO artifacts recorded in artifacts/MANIFEST.
# Manifest: tab-separated, '#' comments, fields:
#   kind  id  path  sha256  essential|-  from|-  info [recipe]   ('-' = none; recipe is optional,
#   out rows only: how 'make products' rebuilds it, see tools/artifacts/products.sh)
# path is relative to artifacts/. Override the dir with ARTIFACTS_DIR (used by tests).
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
ARTIFACTS_DIR=${ARTIFACTS_DIR:-$ROOT/artifacts}
MANIFEST=$ARTIFACTS_DIR/MANIFEST
TAB=$(printf '\t')
CR=$(printf '\r')
NL=$(printf '\n_'); NL=${NL%_}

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
  fails=0; n=0; et=0; em=0; ot=0; om=0
  while IFS=$TAB read -r kind id path sha essential from info recipe || [ -n "$kind" ]; do
    n=$((n+1))
    case "$kind" in ''|'#'*) continue;; esac
    case "$recipe" in *"$TAB"*) info=;; esac
    case "$sha" in *[!0-9a-f]*) sha=;; esac
    if [ -z "$info" ] || [ "${#sha}" != 64 ] || { [ "$kind" != src ] && [ "$kind" != out ]; } \
       || { [ "$essential" != essential ] && [ "$essential" != - ]; }; then
      echo "FAIL line $n: malformed row (need 7 non-empty tab-separated fields, plus an optional recipe; use '-' for none)"
      fails=$((fails+1)); continue
    fi
    file="$ARTIFACTS_DIR/$path"
    if [ "$kind" = src ]; then
      if [ "$essential" = essential ]; then et=$((et+1)); else ot=$((ot+1)); fi
    fi
    if [ "$kind" = out ] && ! has_id src "$from"; then
      echo "FAIL $id: 'from' id '$from' is not a src id"; fails=$((fails+1)); continue
    fi
    if [ ! -f "$file" ]; then
      if [ "$kind" = src ] && [ "$essential" = essential ]; then
        echo "FAIL $id: missing essential $path — get it from: $info"; fails=$((fails+1)); em=$((em+1))
      elif [ "$kind" = src ]; then
        echo "note $id: optional $path not present ($info)"; om=$((om+1))
      fi
      continue
    fi
    got=$(hash_file "$file")
    if [ "$got" != "$sha" ]; then
      if [ "$kind" = src ]; then echo "FAIL $id: $path sha256 mismatch"; fails=$((fails+1))
      else echo "warn $id: $path sha256 differs from manifest (toolchain may differ)"; fi
    fi
  done < "$MANIFEST"
  if [ "$et" = 0 ]; then echo "essential: none listed"
  elif [ "$em" = 0 ]; then echo "essential: all $et present"
  else echo "essential: $em of $et MISSING"; fi
  if [ "$ot" = 0 ]; then echo "optional: none listed"
  elif [ "$om" = 0 ]; then echo "optional: all $ot present"
  else echo "optional: $((ot-om)) of $ot present, $om missing (see notes above)"; fi
  unl=$(for d in src out; do
    [ -d "$ARTIFACTS_DIR/$d" ] || continue
    find "$ARTIFACTS_DIR/$d" -type f | while IFS= read -r f; do
      rel=${f#"$ARTIFACTS_DIR"/}
      has_path "$rel" || echo "$rel"
    done
  done | awk -F/ 'NF>2 {print $1"/"$2"/"; next} {print}' | sort -u)
  if [ -n "$unl" ]; then
    total=$(printf '%s\n' "$unl" | wc -l | tr -d ' ')
    printf '%s\n' "$unl" | head -5 | awk -F/ '{ d=$1"/"; e=substr($0,length(d)+1); if(!(d in l)){o[++n]=d}; l[d]=(d in l)?l[d]", "e:e }
      END{ for(i=1;i<=n;i++) print "note: unlisted files or directories in " o[i] ": " l[o[i]] }'
    [ "$total" -le 5 ] || echo "note: $((total-5)) more unlisted entries"
  fi
  [ "$fails" = 0 ]
}

cmd_list() {
  [ -f "$MANIFEST" ] || { echo "note: no manifest at $MANIFEST"; return 0; }
  while IFS=$TAB read -r kind id path sha essential from info recipe || [ -n "$kind" ]; do
    case "$kind" in ''|'#'*) continue;; esac
    if [ -f "$ARTIFACTS_DIR/$path" ]; then st=present; else st=missing; fi
    [ "$essential" = essential ] && flag=" (essential)" || flag=
    printf '%-4s %-20s %-8s %s%s\n' "$kind" "$id" "$st" "$path" "$flag"
  done < "$MANIFEST"
}

# add <src|out> <path> [--id ID] [--essential] [--from ID] [--info TEXT] [--recipe TEXT]
cmd_add() {
  kind=$1; path=$2; [ $# -ge 2 ] || die "usage: add <src|out> <path> [--id ID] [--essential] [--from ID] [--info TEXT] [--recipe TEXT]"
  shift 2
  id=; essential=-; from=-; info=; recipe=
  while [ $# -gt 0 ]; do
    case "$1" in
      --id) [ $# -ge 2 ] || die "--id needs a value"; id=$2; shift 2;;
      --essential) essential=essential; shift;;
      --from) [ $# -ge 2 ] || die "--from needs a value"; from=$2; shift 2;;
      --info) [ $# -ge 2 ] || die "--info needs a value"; info=$2; shift 2;;
      --recipe) [ $# -ge 2 ] || die "--recipe needs a value"; recipe=$2; shift 2;;
      *) die "unknown option: $1";;
    esac
  done
  case "$kind" in src|out) ;; *) die "kind must be src or out";; esac
  case "$path" in "$kind"/*) ;; *) die "path must be under $kind/ (relative to artifacts/)";; esac
  [ -f "$ARTIFACTS_DIR/$path" ] || die "file not found: $ARTIFACTS_DIR/$path"
  if [ -z "$id" ]; then id=$(basename "$path"); id=${id%.*}; fi
  [ -n "$id" ] || die "empty id; pass --id"
  for v in "$id" "$path" "$from" "$info" "$recipe"; do
    case "$v" in *"$TAB"*|*"$NL"*|*"$CR"*) die "tab/newline characters are not allowed in fields";; esac
  done
  [ ! -f "$MANIFEST" ] || ! awk -F'\t' -v i="$id" '$1!~/^#/ && $2==i {f=1} END{exit !f}' "$MANIFEST" \
    || die "duplicate id: $id"
  [ ! -f "$MANIFEST" ] || ! has_path "$path" || die "duplicate path: $path (use a versioned path, e.g. src/fw140/...)"
  if [ "$kind" = src ]; then
    [ -n "$info" ] || die "src needs --info (where to obtain it)"
    [ "$from" = - ] || die "--from only applies to out"
    [ -z "$recipe" ] || die "--recipe only applies to out"
  else
    [ "$essential" = - ] || die "--essential only applies to src"
    [ "$from" != - ] || die "out needs --from <src id>"
    [ -f "$MANIFEST" ] && has_id src "$from" || die "--from id not found among src entries: $from"
    [ -n "$info" ] || info=unspecified
  fi
  sum=$(hash_file "$ARTIFACTS_DIR/$path" 2>/dev/null)
  case "$sum" in *[!0-9a-f]*|'') sum=;; esac
  [ "${#sum}" = 64 ] || die "could not hash $path (unreadable file or no sha256 tool)"
  if [ ! -f "$MANIFEST" ]; then
    printf '%s\n' '# kind<TAB>id<TAB>path<TAB>sha256<TAB>essential|-<TAB>from|-<TAB>info' \
      '# All fields non-empty; use - for none. path is relative to artifacts/.' > "$MANIFEST"
  fi
  [ -z "$(tail -c1 "$MANIFEST")" ] || printf '\n' >> "$MANIFEST"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s' "$kind" "$id" "$path" "$sum" "$essential" "$from" "$info" >> "$MANIFEST"
  if [ -n "$recipe" ]; then printf '\t%s\n' "$recipe" >> "$MANIFEST"; else printf '\n' >> "$MANIFEST"; fi
  echo "added $kind $id ($sum)"
}

case "$1" in
  check) shift; cmd_check "$@";;
  list) shift; cmd_list "$@";;
  add) shift; cmd_add "$@";;
  *) echo "usage: artifacts.sh check|list|add" >&2; exit 1;;
esac
