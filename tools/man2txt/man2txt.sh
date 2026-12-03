#!/bin/sh
# man2txt.sh <src-id> [name] — render a man-page tar listed in artifacts/MANIFEST as one text file
# under artifacts/out/<src-id>/<name>.txt and register it as an 'out' entry (<src-id>-txt).
# Needs python3 and mandoc (or man).
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
ARTIFACTS_DIR=${ARTIFACTS_DIR:-$ROOT/artifacts}
MANIFEST=$ARTIFACTS_DIR/MANIFEST
die() { echo "man2txt: $*" >&2; exit 1; }

[ $# = 1 ] || [ $# = 2 ] || die "usage: man2txt.sh <src-id> [name]"
id=$1
# optional readable product name: used for the folder, the file and the product id (<name>-txt)
out=${2:-$id}
[ -f "$MANIFEST" ] || die "no manifest at $MANIFEST"
path=$(ID="$id" awk -F'\t' '$1=="src" && $2==ENVIRON["ID"] {print $3; exit}' "$MANIFEST")
[ -n "$path" ] || die "no src entry with id: $id"
[ -f "$ARTIFACTS_DIR/$path" ] || die "missing $path — see 'make artifacts-list'"

name=$(basename "$path"); name=${name%.*}.txt
[ -n "$2" ] && name=$2.txt
outrel=out/$out/$name
mkdir -p "$ARTIFACTS_DIR/out/$out"
python3 -I "$HERE/man2txt.py" "$ARTIFACTS_DIR/$path" "$ARTIFACTS_DIR/$outrel" || die "conversion failed"

if awk -F'\t' -v i="$out-txt" '$1=="out" && $2==i {f=1} END{exit !f}' "$MANIFEST"; then
  echo "man2txt: manifest already lists $out-txt (hash may now differ; that is only a warning)"
else
  ARTIFACTS_DIR=$ARTIFACTS_DIR sh "$ROOT/tools/artifacts/artifacts.sh" add out "$outrel" \
    --id "$out-txt" --from "$id" --info "man2txt plain text of $(basename "$path") (src entry $id)"
fi
