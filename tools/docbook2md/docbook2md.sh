#!/bin/sh
# docbook2md.sh <src-id> [name] — convert a DocBook zip listed in artifacts/MANIFEST to markdown under
# artifacts/out/<src-id>/<name>.md and register it as an 'out' entry (--from <src-id>).
# Re-running regenerates the file; the manifest row is added only if missing.
# Needs python3 only (standard library).
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
ARTIFACTS_DIR=${ARTIFACTS_DIR:-$ROOT/artifacts}
MANIFEST=$ARTIFACTS_DIR/MANIFEST
TAB=$(printf '\t')
die() { echo "docbook2md: $*" >&2; exit 1; }

[ $# = 1 ] || [ $# = 2 ] || die "usage: docbook2md.sh <src-id> [name]"
id=$1
# optional readable product name: used for the folder, the file and the product id (<name>-md)
out=${2:-$id}
[ -f "$MANIFEST" ] || die "no manifest at $MANIFEST"
path=$(ID="$id" awk -F'\t' '$1=="src" && $2==ENVIRON["ID"] {print $3; exit}' "$MANIFEST")
[ -n "$path" ] || die "no src entry with id: $id"
case "$path" in *.zip|*.ZIP) ;; *) die "$path is not a zip";; esac
[ -f "$ARTIFACTS_DIR/$path" ] || die "missing $path — see 'make artifacts-list'"

name=$(basename "$path"); name=${name%.*}.md
[ -n "$2" ] && name=$2.md
outrel=out/$out/$name
mkdir -p "$ARTIFACTS_DIR/out/$out"
python3 -I "$HERE/docbook2md.py" "$ARTIFACTS_DIR/$path" "$ARTIFACTS_DIR/$outrel" || die "conversion failed"

if awk -F'\t' -v i="$out-md" '$1=="out" && $2==i {f=1} END{exit !f}' "$MANIFEST"; then
  echo "docbook2md: manifest already lists $out-md (hash may now differ; that is only a warning)"
else
  ARTIFACTS_DIR=$ARTIFACTS_DIR sh "$ROOT/tools/artifacts/artifacts.sh" add out "$outrel" \
    --id "$out-md" --from "$id" --info "docbook2md markdown of $(basename "$path") (src entry $id)"
fi
