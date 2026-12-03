#!/usr/bin/env python3
"""facts: a small SQLite-backed store of research facts, tasks, leads and tools (stdlib only)."""
import argparse
import datetime
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA_PATH = os.path.join(HERE, "schema.sql")


def now_iso():
    """UTC ISO-8601 timestamp, second precision."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn):
    with open(SCHEMA_PATH) as f:
        conn.executescript(f.read())


def add_task(conn, title, why, kind="explore", role=None, provider=None, model=None,
             territory=None, budget=None, created_by=None):
    # BEGIN IMMEDIATE takes the write lock before reading, so id compute+insert is atomic.
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT MAX(CAST(SUBSTR(id, 3) AS INTEGER)) FROM tasks").fetchone()
    tid = "T-%04d" % ((row[0] or 0) + 1)
    conn.execute(
        "INSERT INTO tasks (id, kind, title, why, territory, role, provider, model, budget,"
        " created_by, created_at, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, kind, title, why, territory, role, provider, model, budget,
         created_by, now_iso(), "open"),
    )
    conn.commit()
    return tid


FACT_KINDS = ("finding", "symbol", "hypothesis", "refutation", "dead-end", "note",
              "question", "answer", "summary", "handoff")


def add_fact(conn, subject, body, task_id, author_role, author_provider=None, author_model=None,
             kind="finding", evidence=None, confidence="medium", fw_version=None,
             local_only=False, tags=None, relates_to=None, supersedes=None):
    """Insert a fact linked to an existing task; returns the new fact id."""
    if kind not in FACT_KINDS:
        raise ValueError("invalid kind %r (allowed: %s)" % (kind, ", ".join(FACT_KINDS)))
    if conn.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone() is None:
        raise ValueError("unknown task %r" % (task_id,))
    cur = conn.execute(
        "INSERT INTO facts (subject, kind, body, evidence, confidence, fw_version, local_only,"
        " tags, task_id, author_role, author_provider, author_model, created_at, relates_to,"
        " supersedes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (subject, kind, body, evidence, confidence, fw_version, 1 if local_only else 0, tags,
         task_id, author_role, author_provider, author_model, now_iso(), relates_to, supersedes),
    )
    conn.commit()
    return cur.lastrowid


def _like_escape(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def similar_facts(conn, subject, body, limit=3):
    """Facts whose subject or body contains the given subject/body (substring), newest first."""
    pats = [p for p in (subject, body) if p]
    if not pats:
        return []
    clauses, params = [], []
    for p in pats:
        like = "%" + _like_escape(p) + "%"
        clauses.append("subject LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\'")
        params += [like, like]
    params.append(limit)
    return conn.execute(
        "SELECT * FROM facts WHERE " + " OR ".join("(%s)" % c for c in clauses) +
        " ORDER BY id DESC LIMIT ?", params).fetchall()


VERDICTS = ("confirmed", "refuted", "unclear")


def _is_own_author(fact, reviewer_model, reviewer_provider):
    """Reviewer identity = (model, optional provider); own author if the models match and the
    providers do not contradict (an unspecified provider on either side is not a mismatch)."""
    if not reviewer_model or reviewer_model != fact["author_model"]:
        return False
    if reviewer_provider and fact["author_provider"]:
        return reviewer_provider == fact["author_provider"]
    return True


def add_review(conn, fact_id, verdict, reviewer_role, reviewer_model=None, note=None,
               reviewer_provider=None):
    """Record a review; returns its id. Only a verifier who is not the author may confirm.

    Own-author rule: reviewer_model == fact.author_model and providers don't contradict.
    Confirming also requires a reviewer_model to be present (identity can't be omitted).
    """
    if verdict not in VERDICTS:
        raise ValueError("invalid verdict %r (allowed: %s)" % (verdict, ", ".join(VERDICTS)))
    fact = conn.execute("SELECT * FROM facts WHERE id=?", (fact_id,)).fetchone()
    if fact is None:
        raise ValueError("unknown fact %r" % (fact_id,))
    if verdict == "confirmed" and reviewer_role != "verifier":
        raise PermissionError("only role 'verifier' may confirm a fact")
    if verdict == "confirmed" and not reviewer_model:
        raise PermissionError("confirming requires reviewer identity (model)")
    if _is_own_author(fact, reviewer_model, reviewer_provider):
        raise PermissionError("a reviewer may not review their own fact")
    cur = conn.execute(
        "INSERT INTO reviews (fact_id, verdict, reviewer_role, reviewer_model,"
        " reviewer_provider, note, at) VALUES (?,?,?,?,?,?,?)",
        (fact_id, verdict, reviewer_role, reviewer_model, reviewer_provider, note, now_iso()))
    conn.commit()
    return cur.lastrowid


def fact_status(conn, fact_id):
    """'superseded' if another fact supersedes it, else latest review verdict, else 'unreviewed'."""
    if conn.execute("SELECT 1 FROM facts WHERE supersedes=? AND id<>?",
                    (fact_id, fact_id)).fetchone():
        return "superseded"
    row = conn.execute("SELECT verdict FROM reviews WHERE fact_id=? ORDER BY at DESC, id DESC"
                       " LIMIT 1", (fact_id,)).fetchone()
    return row["verdict"] if row else "unreviewed"


def build_parser():
    p = argparse.ArgumentParser(prog="facts", description="Facts store CLI.")
    p.add_argument("--db", required=True, help="SQLite database path (always explicit)")
    sub = p.add_subparsers(dest="cmd", required=True)

    task = sub.add_parser("task", help="task operations")
    tsub = task.add_subparsers(dest="sub", required=True)
    ta = tsub.add_parser("add", help="create a task; prints its id")
    ta.add_argument("--title", required=True)
    ta.add_argument("--why", required=True)
    ta.add_argument("--kind", default="explore")
    ta.add_argument("--role")
    ta.add_argument("--provider")
    ta.add_argument("--model")
    ta.add_argument("--territory")
    ta.add_argument("--budget")
    ta.add_argument("--by", dest="created_by")

    fact = sub.add_parser("fact", help="fact operations")
    fsub = fact.add_subparsers(dest="sub", required=True)
    fa = fsub.add_parser("add", help="add a fact; prints its id")
    fa.add_argument("--task", required=True)
    fa.add_argument("--subject", required=True)
    fa.add_argument("--body", required=True)
    fa.add_argument("--role", required=True, help="author role")
    fa.add_argument("--provider")
    fa.add_argument("--model")
    fa.add_argument("--kind", default="finding")
    fa.add_argument("--evidence", help="JSON string, stored verbatim")
    fa.add_argument("--confidence", default="medium")
    fa.add_argument("--fw")
    fa.add_argument("--tags")
    fa.add_argument("--local-only", action="store_true")
    fa.add_argument("--relates-to", type=int)
    fa.add_argument("--supersedes", type=int)
    fa.add_argument("--new", action="store_true", help="skip the similar-facts check")

    rv = sub.add_parser("review", help="review a fact; prints the review id")
    rv.add_argument("--fact", required=True, type=int)
    rv.add_argument("--verdict", required=True)
    rv.add_argument("--role", required=True, help="reviewer role ('verifier' to confirm)")
    rv.add_argument("--provider", help="reviewer provider (own-author check)")
    rv.add_argument("--model", help="reviewer model (own-author check)")
    rv.add_argument("--note")
    return p


def main(argv):
    args = build_parser().parse_args(argv)
    conn = connect(args.db)
    init_db(conn)
    if args.cmd == "task" and args.sub == "add":
        print(add_task(conn, args.title, args.why, kind=args.kind, role=args.role,
                       provider=args.provider, model=args.model, territory=args.territory,
                       budget=args.budget, created_by=args.created_by))
        return 0
    if args.cmd == "fact" and args.sub == "add":
        if not args.new and args.relates_to is None:
            rows = similar_facts(conn, args.subject, args.body)
            if rows:
                print("similar facts exist; pass --relates-to <id> or --new:", file=sys.stderr)
                for r in rows:
                    print("  #%d [%s] %s: %s" % (r["id"], r["kind"], r["subject"], r["body"]))
                return 1
        try:
            fid = add_fact(conn, args.subject, args.body, args.task, args.role,
                           author_provider=args.provider, author_model=args.model,
                           kind=args.kind, evidence=args.evidence, confidence=args.confidence,
                           fw_version=args.fw, local_only=args.local_only, tags=args.tags,
                           relates_to=args.relates_to, supersedes=args.supersedes)
        except ValueError as e:
            print("error: %s" % e, file=sys.stderr)
            return 1
        print(fid)
        return 0
    if args.cmd == "review":
        try:
            rid = add_review(conn, args.fact, args.verdict, args.role,
                             reviewer_model=args.model, note=args.note,
                             reviewer_provider=args.provider)
        except (ValueError, PermissionError) as e:
            print("error: %s" % e, file=sys.stderr)
            return 1
        print(rid)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
