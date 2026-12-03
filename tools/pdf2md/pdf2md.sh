#!/bin/sh
# pdf2md.sh <src-id> [name] — convert a PDF listed in artifacts/MANIFEST to markdown under
# artifacts/out/<src-id>/<name>.md and register it as an 'out' entry (--from <src-id>).
# Re-running regenerates the file; the manifest row is added only if missing (an out hash
# that differs from the manifest is only a warning).
# Needs python3; creates tools/pdf2md/.venv and installs pymupdf4llm on first run.
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
ARTIFACTS_DIR=${ARTIFACTS_DIR:-$ROOT/artifacts}
MANIFEST=$ARTIFACTS_DIR/MANIFEST
TAB=$(printf '\t')
die() { echo "pdf2md: $*" >&2; exit 1; }

[ $# = 1 ] || [ $# = 2 ] || die "usage: pdf2md.sh <src-id> [name]"
id=$1
# optional readable product name: used for the folder, the file and the product id (<name>-md)
out=${2:-$id}
[ -f "$MANIFEST" ] || die "no manifest at $MANIFEST"
path=$(ID="$id" awk -F'\t' '$1=="src" && $2==ENVIRON["ID"] {print $3; exit}' "$MANIFEST")
[ -n "$path" ] || die "no src entry with id: $id"
case "$path" in *.pdf|*.PDF) ;; *) die "$path is not a PDF";; esac
[ -f "$ARTIFACTS_DIR/$path" ] || die "missing $path — see 'make artifacts-list'"

if [ ! -x "$HERE/.venv/bin/python" ]; then
  echo "pdf2md: setting up venv (pymupdf4llm)..." >&2
  python3 -m venv "$HERE/.venv" && "$HERE/.venv/bin/pip" install -q pymupdf4llm || die "venv setup failed"
fi

name=$(basename "$path"); name=${name%.*}.md
[ -n "$2" ] && name=$2.md
outrel=out/$out/$name
mkdir -p "$ARTIFACTS_DIR/out/$out"
"$HERE/.venv/bin/python" "$HERE/pdf2md.py" "$ARTIFACTS_DIR/$path" "$ARTIFACTS_DIR/$outrel" || die "conversion failed"

if awk -F'\t' -v i="$out-md" '$1=="out" && $2==i {f=1} END{exit !f}' "$MANIFEST"; then
  echo "pdf2md: manifest already lists $out-md (hash may now differ; that is only a warning)"
else
  ARTIFACTS_DIR=$ARTIFACTS_DIR sh "$ROOT/tools/artifacts/artifacts.sh" add out "$outrel" \
    --id "$out-md" --from "$id" --info "pymupdf4llm markdown of $(basename "$path"), page markers per page (src entry $id)"
fi
