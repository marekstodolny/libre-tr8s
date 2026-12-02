#!/bin/sh
# Tests for tools/artifacts.sh. Run: sh tools/test-artifacts.sh
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SCRIPT="$ROOT/tools/artifacts.sh"
TAB=$(printf '\t')
FAILS=0; RAN=0

mk() { A=$(mktemp -d); mkdir -p "$A/src" "$A/out"; ARTIFACTS_DIR="$A"; export ARTIFACTS_DIR; }
sha() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1; }
run() { OUT=$(sh "$SCRIPT" "$@" 2>&1); RC=$?; }
# row kind id path sha essential from info
row() { printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$@" >> "$ARTIFACTS_DIR/MANIFEST"; }
ok() { [ "$RC" = "$1" ] || { echo "  rc=$RC want $1; out: $OUT"; return 1; }; }
has() { case "$OUT" in *"$1"*) ;; *) echo "  missing '$1' in: $OUT"; return 1;; esac; }
hasnt() { case "$OUT" in *"$1"*) echo "  unexpected '$1' in: $OUT"; return 1;; esac; }

t_check_ok() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin "$(sha "$A/src/a.bin")" - - url; run check; ok 0; }
t_missing_essential() { mk; row src a src/a.bin "deadbeef" essential - "http://where.to/get"; run check; ok 1 && has "http://where.to/get"; }
t_missing_optional() { mk; row src a src/a.bin deadbeef - - url; run check; ok 0 && has note; }
t_src_mismatch() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin deadbeef - - url; run check; ok 1 && has FAIL; }
t_out_mismatch_warns() { mk; echo hi > "$A/src/a.bin"; echo o > "$A/out/o.bin"; row src a src/a.bin "$(sha "$A/src/a.bin")" - - url; row out o out/o.bin deadbeef - a how; run check; ok 0 && has warn; }
t_out_missing_silent() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin "$(sha "$A/src/a.bin")" - - url; row out ghost out/g.bin deadbeef - a how; run check; ok 0 && hasnt ghost; }
t_unlisted_note() { mk; echo x > "$A/src/stray.bin"; : > "$A/MANIFEST"; run check; ok 0 && has unlisted; }
t_no_manifest() { mk; run check; ok 0 && has "no manifest"; }
t_malformed_row() { mk; printf 'src\ta\tsrc/a.bin\t\t-\t-\turl\n' > "$A/MANIFEST"; run check; ok 1 && has malformed; }
t_out_bad_from() { mk; echo o > "$A/out/o.bin"; row out o out/o.bin "$(sha "$A/out/o.bin")" - nope how; run check; ok 1; }
t_spaces_in_path() { mk; echo hi > "$A/src/my file.bin"; row src a "src/my file.bin" "$(sha "$A/src/my file.bin")" - - url; run check; ok 0 && hasnt FAIL; }

for t in t_check_ok t_missing_essential t_missing_optional t_src_mismatch t_out_mismatch_warns \
         t_out_missing_silent t_unlisted_note t_no_manifest t_malformed_row t_out_bad_from t_spaces_in_path; do
  RAN=$((RAN+1))
  if ( "$t" ); then echo "PASS $t"; else echo "FAIL $t"; FAILS=$((FAILS+1)); fi
done
echo "$((RAN-FAILS))/$RAN passed"
[ "$FAILS" = 0 ]
