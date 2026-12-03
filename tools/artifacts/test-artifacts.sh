#!/bin/sh
# Tests for tools/artifacts/artifacts.sh. Run: sh tools/artifacts/test-artifacts.sh
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SCRIPT="$ROOT/tools/artifacts/artifacts.sh"
TAB=$(printf '\t')
FAILS=0; RAN=0
BADSHA=$(printf '%064d' 0)
NL=$(printf '\n_'); NL=${NL%_}

mk() { A=$(mktemp -d); mkdir -p "$A/src" "$A/out"; ARTIFACTS_DIR="$A"; export ARTIFACTS_DIR; }
sha() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1; }
run() { OUT=$(sh "$SCRIPT" "$@" 2>&1); RC=$?; }
# row kind id path sha essential from info
row() { printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$@" >> "$ARTIFACTS_DIR/MANIFEST"; }
ok() { [ "$RC" = "$1" ] || { echo "  rc=$RC want $1; out: $OUT"; return 1; }; }
has() { case "$OUT" in *"$1"*) ;; *) echo "  missing '$1' in: $OUT"; return 1;; esac; }
hasnt() { case "$OUT" in *"$1"*) echo "  unexpected '$1' in: $OUT"; return 1;; esac; }

t_check_ok() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin "$(sha "$A/src/a.bin")" - - url; run check; ok 0; }
t_missing_essential() { mk; row src a src/a.bin ""$BADSHA"" essential - "http://where.to/get"; run check; ok 1 && has "http://where.to/get"; }
t_missing_optional() { mk; row src a src/a.bin "$BADSHA" - - url; run check; ok 0 && has note; }
t_src_mismatch() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin "$BADSHA" - - url; run check; ok 1 && has FAIL; }
t_out_mismatch_warns() { mk; echo hi > "$A/src/a.bin"; echo o > "$A/out/o.bin"; row src a src/a.bin "$(sha "$A/src/a.bin")" - - url; row out o out/o.bin "$BADSHA" - a how; run check; ok 0 && has warn; }
t_out_missing_silent() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin "$(sha "$A/src/a.bin")" - - url; row out ghost out/g.bin "$BADSHA" - a how; run check; ok 0 && hasnt ghost; }
t_unlisted_note() { mk; echo x > "$A/src/stray.bin"; : > "$A/MANIFEST"; run check; ok 0 && has unlisted; }
t_no_manifest() { mk; run check; ok 0 && has "no manifest"; }
t_malformed_row() { mk; printf 'src\ta\tsrc/a.bin\t\t-\t-\turl\n' > "$A/MANIFEST"; run check; ok 1 && has malformed; }
t_out_bad_from() { mk; echo o > "$A/out/o.bin"; row out o out/o.bin "$(sha "$A/out/o.bin")" - nope how; run check; ok 1; }
t_spaces_in_path() { mk; echo hi > "$A/src/my file.bin"; row src a "src/my file.bin" "$(sha "$A/src/my file.bin")" - - url; run check; ok 0 && hasnt FAIL; }

mrows() { grep -vc '^#' "$ARTIFACTS_DIR/MANIFEST" 2>/dev/null || true; }
t_list() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin "$BADSHA" essential - url; row src b src/b.bin "$BADSHA" - - url; run list; ok 0 && has present && has missing; }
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

t_no_trailing_newline() { mk; printf 'src\ta\tsrc/a.bin\t%s\tessential\t-\turl' "$BADSHA" > "$A/MANIFEST"; run check; ok 1 && has FAIL; }
t_two_mistakes_row() { mk; printf 'src\ta\tsrc/a.bin\t\tessential\t-\tget it\there\n' > "$A/MANIFEST"; run check; ok 1 && has malformed; }
t_bad_sha_malformed() { mk; row src a src/a.bin notahash - - url; run check; ok 1 && has malformed; }
t_option_missing_value() { mk; echo hi > "$A/src/x.bin"; sh "$SCRIPT" add src src/x.bin --info >/dev/null 2>&1 & pid=$!
  sleep 1; if kill -0 $pid 2>/dev/null; then kill -9 $pid; echo "  hung on option without value"; return 1; fi; wait $pid; [ $? = 1 ]; }
t_add_unreadable() { mk; echo hi > "$A/src/x.bin"; chmod 000 "$A/src/x.bin"; run add src src/x.bin --id x --info u; chmod 600 "$A/src/x.bin"; ok 1 && [ ! -f "$A/MANIFEST" ]; }
t_add_newline_info() { mk; echo hi > "$A/src/x.bin"; run add src src/x.bin --id x --info "a${NL}b"; ok 1 && [ ! -f "$A/MANIFEST" ]; }
t_add_empty_id() { mk; echo hi > "$A/src/.fw"; run add src src/.fw --info u; ok 1 && has id; }
t_add_duplicate_path() { mk; echo hi > "$A/src/x.bin"; run add src src/x.bin --id x --info u; ok 0 || return 1
  run add src src/x.bin --id y --info u; ok 1 && has "duplicate path" && [ "$(mrows)" = 1 ]; }
t_add_after_no_newline() { mk; echo hi > "$A/src/x.bin"; printf '# h' > "$A/MANIFEST"; run add src src/x.bin --id x --info u; ok 0 && [ "$(wc -l < "$A/MANIFEST" | tr -d ' ')" = 2 ]; }

t_unlisted_collapsed() { mk; : > "$A/MANIFEST"; i=0; while [ $i -lt 30 ]; do echo x > "$A/src/f$i"; i=$((i+1)); done; run check; ok 0 && has "more unlisted" \
  && [ "$(printf '%s\n' "$OUT" | wc -l | tr -d ' ')" -le 8 ] || { echo "  too many lines"; return 1; }; }

t_unlisted_toplevel() { mk; : > "$A/MANIFEST"; mkdir -p "$A/src/d/e"; echo x > "$A/src/d/a"; echo x > "$A/src/d/e/b"; run check; ok 0 && has "unlisted files or directories in src/: d/" \
  && [ "$(printf '%s\n' "$OUT" | grep -c unlisted)" = 1 ] || { echo "  not rolled up"; return 1; }; }
t_summary_ok() { mk; echo hi > "$A/src/a.bin"; row src a src/a.bin "$(sha "$A/src/a.bin")" essential - url; run check; ok 0 && has "essential: all 1 present" && has "optional: none listed"; }
t_summary_missing() { mk; row src a src/a.bin "$BADSHA" essential - url; row src b src/b.bin "$BADSHA" - - url; run check; ok 1 && has "essential: 1 of 1 MISSING" && has "optional: 0 of 1 present, 1 missing"; }
t_docs_catalog_ok() { mk; : > "$A/MANIFEST"; row src a src/a "$BADSHA" - - u; row out b-md out/b "$BADSHA" - a u; row src tr8s-key src/k "$BADSHA" - - u
  P="$A/page.md"; printf '`a` and `b-md`\n' > "$P"; OUT=$(CATALOG_PAGE="$P" sh "$ROOT/tools/artifacts/check-docs.sh" 2>&1); RC=$?; ok 0; }
t_docs_catalog_missing() { mk; : > "$A/MANIFEST"; row src a src/a "$BADSHA" - - u; row src z src/z "$BADSHA" - - u
  P="$A/page.md"; printf '`a`\n' > "$P"; OUT=$(CATALOG_PAGE="$P" sh "$ROOT/tools/artifacts/check-docs.sh" 2>&1); RC=$?; ok 1 && has "z is in the manifest"; }

# --- recipes and 'make products' (tools/artifacts/products.sh) ---
PROD="$ROOT/tools/artifacts/products.sh"
prun() { OUT=$(sh "$PROD" "$@" 2>&1); RC=$?; }
# mkzip <zip> <member> <text>: a one-member zip made with the standard library
mkzip() { python3 -I -c 'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1],"w"); z.writestr(sys.argv[2], sys.argv[3]); z.close()' "$@"; }
t_recipe_row_ok() { mk; echo hi > "$A/src/a.bin"; echo o > "$A/out/o.bin"; row src a src/a.bin "$(sha "$A/src/a.bin")" - - url
  printf 'out\to\tout/o.bin\t%s\t-\ta\thow\tunzip-member x/y\n' "$(sha "$A/out/o.bin")" >> "$A/MANIFEST"; run check; ok 0 && hasnt malformed; }
t_recipe_extra_field() { mk; printf 'out\to\tout/o.bin\t%s\t-\ta\thow\tunzip-member x\ttoo-many\n' "$BADSHA" > "$A/MANIFEST"; run check; ok 1 && has malformed; }
t_add_recipe() { mk; echo hi > "$A/src/a.bin"; echo o > "$A/out/o.bin"; run add src src/a.bin --id a --info u; run add out out/o.bin --id o --from a --recipe "man2txt tk-man"; ok 0 \
  && grep -q "${TAB}man2txt tk-man\$" "$A/MANIFEST"; }
t_add_recipe_src_rejected() { mk; echo hi > "$A/src/a.bin"; run add src src/a.bin --id a --info u --recipe x; ok 1 && has "--recipe"; }
t_prod_builds_and_reports() { mk; mkzip "$A/src/p.zip" in/z.txt payload
  row src pkg src/p.zip "$(sha "$A/src/p.zip")" - - "get the package from here"
  row src other src/other.zip "$BADSHA" - - "http://where.to/other"
  printf 'out\tz\tout/z.txt\t%s\t-\tpkg\thow\tunzip-member in/z.txt\n' "$BADSHA" >> "$A/MANIFEST"
  printf 'out\tw\tout/w.txt\t%s\t-\tother\thow\tunzip-member in/w.txt\n' "$BADSHA" >> "$A/MANIFEST"
  row out priv out/priv.bin "$BADSHA" - pkg "made privately"
  prun; ok 0 && has "built  z" && has "NOT BUILT" && has "w: needs other (src/other.zip)" && has "http://where.to/other" \
    && has "no public recipe" && [ "$(cat "$A/out/z.txt")" = payload ]; }
t_prod_skips_present() { mk; mkzip "$A/src/p.zip" in/z.txt payload; echo keep > "$A/out/z.txt"
  row src pkg src/p.zip "$(sha "$A/src/p.zip")" - - u
  printf 'out\tz\tout/z.txt\t%s\t-\tpkg\thow\tunzip-member in/z.txt\n' "$BADSHA" >> "$A/MANIFEST"
  prun; ok 0 && has "0 built, 1 already present" && [ "$(cat "$A/out/z.txt")" = keep ]; prun --force; ok 0 && has "built  z" && [ "$(cat "$A/out/z.txt")" = payload ]; }
t_prod_failure_exits_1() { mk; mkzip "$A/src/p.zip" in/z.txt payload; row src pkg src/p.zip "$(sha "$A/src/p.zip")" - - u
  printf 'out\tz\tout/z.txt\t%s\t-\tpkg\thow\tunzip-member no/such/member\n' "$BADSHA" >> "$A/MANIFEST"
  prun; ok 1 && has FAILED && [ ! -f "$A/out/z.txt" ]; prun; ok 1; }
t_prod_chain() { mk; mkdir "$A/t" && echo data > "$A/t/f.txt" && tar -czf "$A/pkg.tgz" -C "$A/t" f.txt
  python3 -I -c 'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1],"w"); z.write(sys.argv[2],"in/s.tgz"); z.close()' "$A/src/p.zip" "$A/pkg.tgz"
  row src pkg src/p.zip "$(sha "$A/src/p.zip")" - - u
  printf 'out\ts\tout/s.tgz\t%s\t-\tpkg\thow\tunzip-member in/s.tgz\n' "$BADSHA" >> "$A/MANIFEST"
  printf 'out\ttree\tout/tree/f.txt\t%s\t-\tpkg\thow\tuntar-gz s out/tree\n' "$BADSHA" >> "$A/MANIFEST"
  prun; ok 0 && has "built  s" && has "built  tree" && [ "$(cat "$A/out/tree/f.txt")" = data ]; }
t_prod_chain_missing_dep() { mk; row src pkg src/p.zip "$BADSHA" - - "get pkg"
  printf 'out\ts\tout/s.tgz\t%s\t-\tpkg\thow\tunzip-member in/s.tgz\n' "$BADSHA" >> "$A/MANIFEST"
  printf 'out\ttree\tout/tree/f.txt\t%s\t-\tpkg\thow\tuntar-gz s out/tree\n' "$BADSHA" >> "$A/MANIFEST"
  prun; ok 0 && has "tree: needs product s first" && has "get pkg"; }
t_prod_no_manifest() { mk; prun; ok 0 && has "no manifest"; }
for t in t_check_ok t_missing_essential t_missing_optional t_src_mismatch t_out_mismatch_warns \
         t_out_missing_silent t_unlisted_note t_no_manifest t_malformed_row t_out_bad_from t_spaces_in_path \
         t_list t_add_src t_add_out_requires_from t_add_out_from_unknown t_add_missing_file t_add_duplicate_id \
         t_add_creates_manifest t_add_src_requires_info t_add_info_with_tab t_add_default_id t_add_wrong_dir \
         t_no_trailing_newline t_two_mistakes_row t_bad_sha_malformed t_option_missing_value t_add_unreadable \
         t_add_newline_info t_add_empty_id t_add_duplicate_path t_add_after_no_newline t_unlisted_collapsed t_unlisted_toplevel t_summary_ok t_summary_missing t_docs_catalog_ok t_docs_catalog_missing \
         t_recipe_row_ok t_recipe_extra_field t_add_recipe t_add_recipe_src_rejected t_prod_builds_and_reports t_prod_skips_present \
         t_prod_failure_exits_1 t_prod_chain t_prod_chain_missing_dep t_prod_no_manifest; do
  RAN=$((RAN+1))
  if ( "$t" ); then echo "PASS $t"; else echo "FAIL $t"; FAILS=$((FAILS+1)); fi
done
echo "$((RAN-FAILS))/$RAN passed"
[ "$FAILS" = 0 ]
