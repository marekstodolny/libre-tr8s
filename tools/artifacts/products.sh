#!/bin/sh
# products.sh — build every product (manifest 'out' row with a recipe) whose sources are present,
# and say plainly which ones could not be built and what is missing.
#   products.sh [--force]        --force rebuilds products that already exist
# Recipes (8th manifest field of an 'out' row; none = no public recipe):
#   pdf2md [name] | docbook2md [name] | man2txt [name]   converter on the row's 'from' src entry
#   unzip-member <path-in-zip>                           one member of the row's 'from' zip, unchanged
#   untar-gz <out-id> <dir>                              unpack another product (a .tar.gz) into <dir>
# Exit 0 when everything buildable was built (missing sources are reported, not an error);
# exit 1 when a build failed. Override the dir with ARTIFACTS_DIR (used by tests).
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
ARTIFACTS_DIR=${ARTIFACTS_DIR:-$ROOT/artifacts}
MANIFEST=$ARTIFACTS_DIR/MANIFEST
TAB=$(printf '\t')
NL=$(printf '\n_'); NL=${NL%_}
force=0; [ "$1" = --force ] && force=1

[ -f "$MANIFEST" ] || { echo "products: no manifest at $MANIFEST"; exit 0; }

hash_file() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"
  elif command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"
  else openssl dgst -sha256 "$1" | sed 's/^.*= //'; fi | cut -d' ' -f1
}
# field <kind> <id> <n>: n-th tab field of the manifest row
field() { K=$1 I=$2 N=$3 awk -F'\t' '$1==ENVIRON["K"] && $2==ENVIRON["I"] {print $(ENVIRON["N"]+0); exit}' "$MANIFEST"; }

built=0; present=0; nbuilt=0; failed=0
missing=; nopub=; fails=
note() { eval "$1=\"\${$1}\$2\$NL\""; }

while IFS=$TAB read -r kind id path sha essential from info recipe || [ -n "$kind" ]; do
  case "$kind" in out) ;; *) continue;; esac
  file=$ARTIFACTS_DIR/$path
  case "$recipe" in ''|-) recipe=;; esac
  if [ -z "$recipe" ]; then
    if [ -f "$file" ]; then present=$((present+1)); else
      nbuilt=$((nbuilt+1)); note nopub "  $id: no public recipe — $info"; fi
    continue
  fi
  if [ -f "$file" ] && [ "$force" = 0 ]; then present=$((present+1)); continue; fi

  set -- $recipe; tool=$1; a1=$2; a2=$3
  # what must exist first
  case "$tool" in
    untar-gz)
      dep=$(field out "$a1" 3)
      if [ -z "$dep" ] || [ ! -f "$ARTIFACTS_DIR/$dep" ]; then
        note missing "  $id: needs product $a1 first (its own source is missing; see above)"; continue; fi
      srcfile=$ARTIFACTS_DIR/$dep ;;
    *)
      sp=$(field src "$from" 3)
      if [ -z "$sp" ]; then note fails "  $id: 'from' $from is not a src entry"; failed=$((failed+1)); continue; fi
      if [ ! -f "$ARTIFACTS_DIR/$sp" ]; then
        note missing "  $id: needs $from ($sp) — get it from: $(field src "$from" 7)"; continue; fi
      srcfile=$ARTIFACTS_DIR/$sp ;;
  esac

  mkdir -p "$(dirname "$file")"
  case "$tool" in
    pdf2md|docbook2md|man2txt)
      out=$(ARTIFACTS_DIR=$ARTIFACTS_DIR sh "$ROOT/tools/$tool/$tool.sh" "$from" $a1 2>&1) ; rc=$? ;;
    unzip-member)
      # write beside, then move into place, so a failed extract never leaves an empty product
      out=$(unzip -p "$srcfile" "$a1" > "$file.part" 2>&1) && mv "$file.part" "$file"; rc=$? ;;
    untar-gz)
      mkdir -p "$ARTIFACTS_DIR/$a2" && out=$(tar -xzf "$srcfile" -C "$ARTIFACTS_DIR/$a2" 2>&1); rc=$? ;;
    *) out="unknown recipe '$tool'"; rc=1 ;;
  esac
  if [ "$rc" != 0 ] || [ ! -f "$file" ]; then
    note fails "  $id: $tool failed: $(printf '%s' "$out" | tail -n 2 | tr '\n' ' ')"; failed=$((failed+1)); continue
  fi
  got=$(hash_file "$file")
  if [ "$got" = "$sha" ]; then echo "built  $id"; else echo "built  $id (warn: sha256 differs from the manifest; tool versions may differ)"; fi
  built=$((built+1))
done < "$MANIFEST"

echo "products: $built built, $present already present"
if [ -n "$missing" ]; then
  echo "NOT BUILT — sources missing (obtain them, then run 'make products' again):"
  printf '%s' "$missing"
fi
if [ -n "$nopub" ]; then
  echo "Not buildable here (no public recipe):"
  printf '%s' "$nopub"
fi
if [ -n "$fails" ]; then
  echo "FAILED:"
  printf '%s' "$fails"
fi
[ "$failed" = 0 ]
