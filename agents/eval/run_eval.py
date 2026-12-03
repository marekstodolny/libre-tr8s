#!/usr/bin/env python3
"""Smoke-test eval for the agent pipeline (Plan 5, spec §13).

Offline (test-invoked, no live stack, no spend):
  check            validate the cases and self-test the scorer
  score --db DB    measure how many known answers appear in a facts db

Owner-run (needs the live T3 stack + spends DeepSeek API):
  run --db DB      seed each case's territory as a ready lead against a live server

Scoring is deliberately simple and honest: a case passes only when some recorded
fact's body contains one of the case's `assert_any` keywords. A missing db, an empty
db, or no matching fact all score FAIL — never a vacuous pass.
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
CASES = os.path.join(HERE, "cases.toml")
FACTS = [sys.executable, "-I", os.path.join(REPO, "agents", "facts", "facts.py")]
REQUIRED = ("id", "territory", "subject", "anchor", "assert_any", "hide_docs")


def load_cases(path):
    with open(path, "rb") as f:
        return tomllib.load(f).get("case", [])


def score_case(case, facts):
    """True iff SOME single fact ties the answer to this case's locus: its subject+body
    contains the case's distinctive `anchor` (the offset/term that pins it to this case)
    AND at least one `assert_any` keyword. Requiring both, in the same fact, stops a
    generic keyword (e.g. "count") from passing one case off another case's finding when
    several cases share one facts db (the owner-run live path seeds all cases together).
    Matching anchor/keyword in body (not an exact subject string) keeps it robust to
    whatever subject name the explorer chose."""
    kws = [k.lower() for k in case.get("assert_any", [])]
    anchor = (case.get("anchor") or "").lower()
    if not kws or not anchor:
        return False
    for fact in facts:
        text = ((fact.get("subject") or "") + " " + (fact.get("body") or "")).lower()
        if anchor in text and any(k in text for k in kws):
            return True
    return False


def facts_in_db(db, task=None):
    cmd = FACTS + ["--db", db, "search", "--all", "--json"]
    if task:
        cmd += ["--task", task]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        return []
    try:
        return json.loads(out.stdout).get("results", [])
    except json.JSONDecodeError:
        return []


def cmd_check(args):
    cases = load_cases(args.cases)
    errs = []
    if not cases:
        errs.append("no cases loaded")
    seen = set()
    for i, c in enumerate(cases):
        cid = c.get("id", "#%d" % i)
        for k in REQUIRED:
            if k not in c:
                errs.append("%s: missing field %r" % (cid, k))
        if cid in seen:
            errs.append("duplicate case id: %s" % cid)
        seen.add(cid)
        if not c.get("assert_any"):
            errs.append("%s: assert_any is empty" % cid)
        for d in c.get("hide_docs", []):
            if not os.path.exists(os.path.join(REPO, d)):
                errs.append("%s: hide_doc does not exist: %s" % (cid, d))
    # Self-test the scorer so a broken scorer fails the gate, not the data.
    probe = {"id": "_", "anchor": "0x10", "assert_any": ["count"]}
    if not score_case(probe, [{"subject": "entry.0x10", "body": "a per-section COUNT"}]):
        errs.append("scorer: anchor + keyword in one fact must pass")
    if score_case(probe, [{"subject": "entry.0x10", "body": "this is a type tag"}]):
        errs.append("scorer: anchor without the keyword must fail")
    if score_case(probe, [{"subject": "header.0x38", "body": "a COUNT-derived checksum"}]):
        errs.append("scorer: keyword under a DIFFERENT anchor must fail (no cross-case pass)")
    if score_case(probe, []):
        errs.append("scorer: empty facts must fail (no vacuous pass)")
    if errs:
        print("eval check FAILED:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 1
    print("eval check OK: %d cases" % len(cases))
    return 0


def cmd_score(args):
    cases = load_cases(args.cases)
    if not os.path.exists(args.db):
        print("eval score: facts db not found: %s  (0/%d)" % (args.db, len(cases)), file=sys.stderr)
        return 1
    facts = facts_in_db(args.db, task=args.task)
    npass = 0
    for c in cases:
        ok = score_case(c, facts)
        npass += 1 if ok else 0
        print("  [%s] %s" % ("PASS" if ok else "FAIL", c["id"]))
    print("eval score: %d/%d known answers rediscovered" % (npass, len(cases)))
    return 0 if npass == len(cases) else 1


def _server_up(port):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        return s.connect_ex(("127.0.0.1", int(port))) == 0
    finally:
        s.close()


def cmd_run(args):
    # OWNER-RUN: needs the live T3 stack and spends DeepSeek API.
    if not _server_up(args.port):
        print("eval run: no T3 server on 127.0.0.1:%s; start it with 'make agents-up'." % args.port,
              file=sys.stderr)
        return 1
    cases = load_cases(args.cases)
    print("eval run (owner): removing each case's hide_docs from the worker baseRef is a")
    print("manual step (otherwise the explorer can read the answer). This seeds the")
    print("territories as ready leads; dispatch will explore them.")
    for c in cases:
        subprocess.run(
            FACTS + ["--db", args.db, "lead", "add", "--title", c["territory"],
                     "--why", "eval case %s" % c["id"], "--priority", "5", "--status", "ready"],
            check=False,
        )
    print("seeded %d eval leads into %s." % (len(cases), args.db))
    print("next: 'make agents-explore', wait for the runs, then:")
    print("  python3 agents/eval/run_eval.py score --db %s" % args.db)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="run_eval")
    ap.add_argument("--cases", default=CASES)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sp = sub.add_parser("score")
    sp.add_argument("--db", required=True)
    sp.add_argument("--task", default=None)
    rp = sub.add_parser("run")
    rp.add_argument("--db", required=True)
    rp.add_argument("--port", default="3791")
    args = ap.parse_args(argv)
    return {"check": cmd_check, "score": cmd_score, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
