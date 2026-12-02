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

mrows() { grep -vc '^#' "$ARTIFACTS_DIR/MANIFEST" 2>/dev/null || true; }
t_list() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin deadbeef essential - url; row src b src/b.bin deadbeef - - url; run list; ok 0 && has present && has missing; }
t_add_src() { mk; echo hi > "$A/src/x.bin"; run add src src/x.bin --id x --essential --info http://u; ok 0 || return 1
  grep -q "^src${TAB}x${TAB}src/x.bin${TAB}$(sha "$A/src/x.bin")${TAB}essential${TAB}-${TAB}http://u\$" "$A/MANIFEST" || { echo "  bad row: $(cat "$A/MANIFEST")"; return 1; }
  run check; ok 0; }
t_add_out_requires_from() { mk; echo o > "$A/out/o.bin"; : > "$A/MANIFEST"; run add out out/o.bin --id o; ok 1 && has "--from" && [ "$(mrows)" = 0 ]; }
t_add_out_from_unknown() { mk; echo o > "$A/out/o.bin"; : > "$A/MANIFEST"; run add out out/o.bin --id o --from nope; ok 1 && has nope && [ "$(mrows)" = 0 ]; }
t_add_missing_file() { mk; : > "$A/MANIFEST"; run add src src/none.bin --id n --info u; ok 1 && has "not found" && [ "$(mrows)" = 0 ]; }
t_add_duplicate_id() { mk; echo hi > "$A/src/x.bin"; echo hi > "$A/src/y.bin"; run add src src/x.bin --id x --info u; ok 0 || return 1
  run add src src/y.bin --id x --info u; ok 1 && has duplicate && [ "$(mrows)" = 1 ]; }
t_add_creates_manifest() { mk; echo hi > "$A/src/x.bin"; run add src src/x.bin --id x --info u; ok 0 && head -1 "$A/MANIFEST" | grep -q '^#'; }
t_add_src_requires_info() { mk; echo hi > "$A/src/x.bin"; run add src src/x.bin --id x; ok 1 && has "--info" && [ ! -f "$A/MANIFEST" ]; }
t_add_info_with_tab() { mk; echo hi > "$A/src/x.bin"; run add src src/x.bin --id x --info "a${TAB}b"; ok 1 && has tab && [ ! -f "$A/MANIFEST" ]; }
t_add_default_id() { mk; echo hi > "$A/src/fw.bin"; run add src src/fw.bin --info u; ok 0 && grep -q "^src${TAB}fw${TAB}" "$A/MANIFEST"; }
t_add_wrong_dir() { mk; echo hi > "$A/out/o.bin"; run add src out/o.bin --id o --info u; ok 1 && has "src/"; }

for t in t_check_ok t_missing_essential t_missing_optional t_src_mismatch t_out_mismatch_warns \
         t_out_missing_silent t_unlisted_note t_no_manifest t_malformed_row t_out_bad_from t_spaces_in_path \
         t_list t_add_src t_add_out_requires_from t_add_out_from_unknown t_add_missing_file t_add_duplicate_id \
         t_add_creates_manifest t_add_src_requires_info t_add_info_with_tab t_add_default_id t_add_wrong_dir; do
  RAN=$((RAN+1))
  if ( "$t" ); then echo "PASS $t"; else echo "FAIL $t"; FAILS=$((FAILS+1)); fi
done
echo "$((RAN-FAILS))/$RAN passed"
[ "$FAILS" = 0 ]
