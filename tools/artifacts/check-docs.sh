#!/bin/sh
# check-docs.sh — every artifacts/MANIFEST id must be described on the docs catalog page.
# Private, user-supplied material (ids containing "key") is intentionally left undocumented.
# Overrides for tests: ARTIFACTS_DIR, CATALOG_PAGE.
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
MANIFEST=${ARTIFACTS_DIR:-$ROOT/artifacts}/MANIFEST
PAGE=${CATALOG_PAGE:-$ROOT/docs/guides/artifact-catalog.md}
[ -f "$MANIFEST" ] || { echo "check-docs: no manifest at $MANIFEST"; exit 0; }
[ -f "$PAGE" ] || { echo "check-docs: missing $PAGE" >&2; exit 1; }
missing=0
for id in $(awk -F'\t' '$1!~/^#/ && NF>=3 {print $2}' "$MANIFEST"); do
  case "$id" in *key*) continue;; esac
  grep -qF "\`$id\`" "$PAGE" || { echo "check-docs: $id is in the manifest but not described in the catalog" >&2; missing=$((missing+1)); }
done
[ "$missing" = 0 ] && echo "check-docs: every manifest entry is described"
[ "$missing" = 0 ]
