#!/bin/sh
# kref.sh — capped lookups in the BYO T-Kernel / uT-Kernel references. Every command prints a
# bounded amount; none dumps a whole document. POSIX sh + awk + grep.
#   kref.sh where <term>          which sources mention it, with hit counts (no text)
#   kref.sh api <name> [maxlines] one API call: uT-Kernel spec section, else T-Kernel man page
#   kref.sh grep <term> [source] [maxhits]   matching lines, line-numbered, 160 cols, capped
#   kref.sh src <pattern> [maxhits]          grep the uT-Kernel 2.00.00 source tree, capped
# sources for grep: ut (default) | tk | t2ex
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
O=${ARTIFACTS_DIR:-$ROOT/artifacts}/out
UT=$O/utk-spec/utk-spec.md
TK=$O/tk-man/tk-man.txt
T2=$O/t2ex-spec/t2ex-spec.md
SRC=$O/utk-2.00.00/source/utkernel_source
die() { echo "kref: $*" >&2; exit 1; }
need() { [ -e "$1" ] || die "missing $1 — see docs/guides/artifact-catalog.md (make docbook2md / man2txt / pdf2md, with NAME=utk-spec / tk-man / t2ex-spec)"; }
cap() { cut -c1-160 | head -n "$1"; }

cmd=$1; [ -n "$cmd" ] || die "usage: kref.sh where|api|grep|src ... (see header)"; shift
case $cmd in
where)
  t=$1; [ -n "$t" ] || die "where <term>"
  for f in "$UT" "$TK" "$T2"; do
    [ -e "$f" ] && printf '%6s  %s\n' "$(grep -c -i -F -- "$t" "$f")" "${f#$O/}"
  done
  [ -d "$SRC" ] && printf '%6s  %s\n' "$(grep -r -l -F -- "$t" "$SRC" 2>/dev/null | wc -l | tr -d ' ')" "utk-2.00.00 source (files)"
  ;;
api)
  n=$1; max=${2:-80}; [ -n "$n" ] || die "api <name> [maxlines]"
  need "$UT"
  # an API section is a heading whose text is the name; its depth varies by chapter (####..#####),
  # and it ends at the next heading of the same or shallower depth
  out=$(awk -v n="$n" '
    /^#+ / { match($0, /^#+/); d = RLENGTH
             if (on && d <= lvl) exit
             if (!on && d >= 4 && $2 == n && NF == 2) { on = 1; lvl = d } }
    on { print }' "$UT")
  if [ -n "$out" ]; then echo "[uT-Kernel 2.0 spec]"; printf '%s\n' "$out" | cap "$max"; exit 0; fi
  need "$TK"
  out=$(awk -v n="$n" '
    /^=== / { if (on) exit; on = ($2 == n ".2" || $2 == n ".3") }
    on { print }' "$TK")
  if [ -n "$out" ]; then echo "[T-Kernel 2.00.00 man page; no uT-Kernel spec section by that name]"; printf '%s\n' "$out" | cap "$max"; exit 0; fi
  die "no API section named $n (try: kref.sh grep $n)"
  ;;
grep)
  t=$1; s=${2:-ut}; max=${3:-25}; [ -n "$t" ] || die "grep <term> [ut|tk|t2ex] [maxhits]"
  case $s in ut) f=$UT;; tk) f=$TK;; t2ex) f=$T2;; *) die "source must be ut|tk|t2ex";; esac
  need "$f"; grep -n -i -F -- "$t" "$f" | cap "$max"
  ;;
src)
  p=$1; max=${2:-25}; [ -n "$p" ] || die "src <pattern> [maxhits]"
  need "$SRC"; grep -r -n -I -E -- "$p" "$SRC" | sed "s|^$SRC/||" | cap "$max"
  ;;
*) die "unknown command $cmd" ;;
esac
