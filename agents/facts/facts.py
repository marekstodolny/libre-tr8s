#!/usr/bin/env python3
"""facts: a small SQLite-backed store of research facts, tasks, leads and tools (stdlib only)."""
import argparse
import datetime
import hashlib
import json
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


def fts_query(text):
    """Arbitrary user text -> safe FTS5 MATCH string: each whitespace token is a quoted phrase."""
    return " ".join('"%s"' % t.replace('"', '""') for t in text.split())


_STATUS_SQL = (
    "CASE WHEN EXISTS (SELECT 1 FROM facts s WHERE s.supersedes=f.id AND s.id<>f.id)"
    " THEN 'superseded' ELSE COALESCE((SELECT verdict FROM reviews r WHERE r.fact_id=f.id"
    " ORDER BY r.at DESC, r.id DESC LIMIT 1), 'unreviewed') END")


def search_facts(conn, query=None, *, status=None, kind=None, subject=None, task=None,
                 author=None, since=None, fw=None, limit=3, include_hidden=False):
    """Returns (total_count, rows). Rows carry `status` and `snippet`. Ranked by bm25 when a
    query is given, else newest first. refuted/superseded are hidden unless asked for."""
    match = fts_query(query) if query and query.strip() else None
    where, params = [], []
    if match:
        where.append("facts_fts MATCH ?")
        params.append(match)
    for col, val in (("f.kind", kind), ("f.subject", subject), ("f.task_id", task),
                     ("f.author_model", author), ("f.fw_version", fw)):
        if val is not None:
            where.append(col + " = ?")
            params.append(val)
    if since is not None:
        where.append("f.created_at >= ?")
        params.append(since)
    if status is not None:
        where.append("(%s) = ?" % _STATUS_SQL)
        params.append(status)
    elif not include_hidden:
        where.append("(%s) NOT IN ('refuted','superseded')" % _STATUS_SQL)
    frm = "facts f JOIN facts_fts ON facts_fts.rowid=f.id" if match else "facts f"
    wsql = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute("SELECT COUNT(*) FROM " + frm + wsql, params).fetchone()[0]
    if match:
        snip = "snippet(facts_fts, -1, '[', ']', '...', 12)"
        order = "bm25(facts_fts), f.id DESC"
    else:
        snip = "substr(f.body, 1, 100)"
        order = "f.id DESC"
    sql = ("SELECT f.*, (%s) AS status, %s AS snippet FROM %s%s ORDER BY %s" %
           (_STATUS_SQL, snip, frm, wsql, order))
    if limit is not None:
        sql += " LIMIT ?"
        params = params + [limit]
    return total, conn.execute(sql, params).fetchall()


def show_fact(conn, fact_id):
    row = conn.execute("SELECT f.*, (%s) AS status FROM facts f WHERE f.id=?" % _STATUS_SQL,
                       (fact_id,)).fetchone()
    if row is None:
        raise ValueError("unknown fact %r" % (fact_id,))
    return row


def facts_for_subject(conn, subject):
    return conn.execute("SELECT f.*, (%s) AS status FROM facts f WHERE f.subject=?"
                        " ORDER BY f.created_at, f.id" % _STATUS_SQL, (subject,)).fetchall()


LEAD_CLOSE_STATUSES = ("done", "dead", "promoted", "ready")


def add_lead(conn, title, why_interesting=None, cheapest_next_test=None, priority=3,
             parent_lead=None, source_fact=None, hops=0, status="proposed"):
    """Insert a lead; returns its id. A child lead (parent set, hops<=2, priority>=3) is
    auto-promoted to 'ready'; a direct caller may pass status='ready' explicitly."""
    if parent_lead is not None and hops <= 2 and priority >= 3:
        status = "ready"
    cur = conn.execute(
        "INSERT INTO leads (title, why_interesting, cheapest_next_test, parent_lead,"
        " source_fact, status, priority, hops, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (title, why_interesting, cheapest_next_test, parent_lead, source_fact, status,
         priority, hops, now_iso()),
    )
    conn.commit()
    return cur.lastrowid


def claim_leads(conn, limit, spend_today=0.0, daily_cap=None, task_id=None):
    """Atomically claim up to `limit` ready leads (priority desc, oldest first).

    One UPDATE ... WHERE id IN (SELECT ...) RETURNING statement: SQLite's write lock makes
    it indivisible, so concurrent callers never claim the same lead.
    """
    if daily_cap is not None and spend_today >= daily_cap:
        return []
    rows = conn.execute(
        "UPDATE leads SET status='claimed', claimed_by_task=? WHERE id IN ("
        " SELECT id FROM leads WHERE status='ready'"
        " ORDER BY priority DESC, created_at ASC, id ASC LIMIT ?) RETURNING *",
        (task_id, limit),
    ).fetchall()
    conn.commit()
    return sorted(rows, key=lambda r: (-(r["priority"] or 0), r["created_at"], r["id"]))


def close_lead(conn, lead_id, status):
    if status not in LEAD_CLOSE_STATUSES:
        raise ValueError("invalid status %r (allowed: %s)" % (status, ", ".join(LEAD_CLOSE_STATUSES)))
    conn.execute("UPDATE leads SET status=? WHERE id=?", (status, lead_id))
    conn.commit()


def spend_today(conn):
    """Sum of tasks.cost for tasks created today (UTC); NULL cost counts as 0."""
    today = now_iso()[:10]
    row = conn.execute("SELECT COALESCE(SUM(COALESCE(cost, 0)), 0) FROM tasks"
                       " WHERE substr(created_at, 1, 10)=?", (today,)).fetchone()
    return float(row[0])


def open_leads(conn, limit=10, status="proposed"):
    return conn.execute("SELECT * FROM leads WHERE status=?"
                        " ORDER BY priority DESC, created_at ASC, id ASC LIMIT ?",
                        (status, limit)).fetchall()


def add_tool(conn, name, path, usage, test_cmd, author_task, sha256=None, status="scratch"):
    """Register or update a tool by name (uses is preserved on update)."""
    if sha256 is None and path and os.path.isfile(path):
        with open(path, "rb") as f:
            sha256 = hashlib.sha256(f.read()).hexdigest()
    with conn:
        conn.execute(
            "INSERT INTO tools (name, path, usage, test_cmd, sha256, author_task, uses, status)"
            " VALUES (?,?,?,?,?,?,0,?)"
            " ON CONFLICT(name) DO UPDATE SET path=excluded.path, usage=excluded.usage,"
            " test_cmd=excluded.test_cmd, sha256=excluded.sha256,"
            " author_task=excluded.author_task, status=excluded.status",
            (name, path, usage, test_cmd, sha256, author_task, status))


def find_tools(conn, query):
    like = "%" + _like_escape(query) + "%"
    return conn.execute("SELECT * FROM tools WHERE name LIKE ? ESCAPE '\\'"
                        " OR usage LIKE ? ESCAPE '\\' ORDER BY name",
                        (like, like)).fetchall()


def use_tool(conn, name):
    """Increment a tool's use count; returns the new count."""
    with conn:
        cur = conn.execute("UPDATE tools SET uses=COALESCE(uses,0)+1 WHERE name=?", (name,))
        if cur.rowcount == 0:
            raise ValueError("no such tool: %s" % name)
        return conn.execute("SELECT uses FROM tools WHERE name=?", (name,)).fetchone()[0]


def graduate_candidates(conn, min_uses=2):
    return conn.execute("SELECT * FROM tools WHERE uses>=? AND status='scratch'"
                        " ORDER BY uses DESC, name", (min_uses,)).fetchall()


def _line(r):
    return "#%d [%s/%s] %s: %s" % (r["id"], r["kind"], r["status"], r["subject"],
                                   " ".join((r["snippet"] if "snippet" in r.keys()
                                             else r["body"] or "").split()))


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

    se = sub.add_parser("search", help="search facts (count first)")
    se.add_argument("query", nargs="?")
    se.add_argument("--status")
    se.add_argument("--kind")
    se.add_argument("--subject")
    se.add_argument("--task")
    se.add_argument("--author", help="author model")
    se.add_argument("--since", help="ISO date/time lower bound on created_at")
    se.add_argument("--fw")
    se.add_argument("--limit", type=int, default=3)
    se.add_argument("--all", action="store_true", help="no limit; include refuted/superseded")
    se.add_argument("--json", action="store_true")

    sh = sub.add_parser("show", help="show one fact")
    sh.add_argument("id", type=int)
    sh.add_argument("--json", action="store_true")

    su = sub.add_parser("subject", help="all facts for a subject, chronological")
    su.add_argument("key")
    su.add_argument("--json", action="store_true")
    le = sub.add_parser("lead", help="leads queue")
    lsub = le.add_subparsers(dest="sub", required=True)
    la = lsub.add_parser("add", help="add a lead; prints its id")
    la.add_argument("--title", required=True)
    la.add_argument("--why")
    la.add_argument("--test", help="cheapest next test")
    la.add_argument("--priority", type=int, default=3)
    la.add_argument("--parent", type=int)
    la.add_argument("--source-fact", type=int)
    la.add_argument("--hops", type=int, default=0)
    la.add_argument("--status", default="proposed")
    lc = lsub.add_parser("claim", help="atomically claim ready leads")
    lc.add_argument("--limit", type=int, required=True)
    lc.add_argument("--daily-cap", type=float, help="claim nothing if spend today >= cap")
    lc.add_argument("--spend-today", type=float, help="override spend (default: from tasks)")
    lc.add_argument("--task")
    lc.add_argument("--json", action="store_true")
    lx = lsub.add_parser("close", help="set a lead's status (done|dead|promoted|ready)")
    lx.add_argument("id", type=int)
    lx.add_argument("--status", required=True)
    ll = lsub.add_parser("list", help="list leads by status")
    ll.add_argument("--status", default="proposed")
    ll.add_argument("--limit", type=int, default=10)
    ll.add_argument("--json", action="store_true")
    to = sub.add_parser("tool", help="tool registry")
    osub = to.add_subparsers(dest="sub", required=True)
    oa = osub.add_parser("add", help="register or update a tool")
    oa.add_argument("--name", required=True)
    oa.add_argument("--path", required=True)
    oa.add_argument("--usage", required=True)
    oa.add_argument("--test", help="test command")
    oa.add_argument("--task")
    oa.add_argument("--sha256")
    oa.add_argument("--status", default="scratch")
    of = osub.add_parser("find", help="substring search over name+usage")
    of.add_argument("query")
    of.add_argument("--json", action="store_true")
    ou = osub.add_parser("use", help="record a use; prints new count")
    ou.add_argument("name")
    oc = osub.add_parser("candidates", help="scratch tools worth graduating")
    oc.add_argument("--min-uses", type=int, default=2)
    oc.add_argument("--json", action="store_true")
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
    if args.cmd == "search":
        total, rows = search_facts(
            conn, args.query, status=args.status, kind=args.kind, subject=args.subject,
            task=args.task, author=args.author, since=args.since, fw=args.fw,
            limit=None if args.all else args.limit, include_hidden=args.all)
        if args.json:
            print(json.dumps({"count": total, "results": [dict(r) for r in rows]}))
            return 0
        print("%d matches \u00b7 showing %d best \u00b7 more: --limit N | --all | "
              "facts show ID | --subject S" % (total, len(rows)))
        for r in rows:
            print(_line(r))
        return 0
    if args.cmd == "show":
        try:
            r = show_fact(conn, args.id)
        except ValueError as e:
            print("error: %s" % e, file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(dict(r)))
        else:
            for k in r.keys():
                print("%s: %s" % (k, r[k]))
        return 0
    if args.cmd == "subject":
        rows = facts_for_subject(conn, args.key)
        if args.json:
            print(json.dumps({"count": len(rows), "results": [dict(r) for r in rows]}))
        else:
            print("%d facts for %s" % (len(rows), args.key))
            for r in rows:
                print(_line(r))
        return 0
    if args.cmd == "lead":
        if args.sub == "add":
            print(add_lead(conn, args.title, args.why, args.test, args.priority, args.parent,
                           args.source_fact, args.hops, args.status))
            return 0
        if args.sub == "claim":
            spent = args.spend_today if args.spend_today is not None else spend_today(conn)
            rows = claim_leads(conn, args.limit, spent, args.daily_cap, args.task)
        elif args.sub == "close":
            try:
                close_lead(conn, args.id, args.status)
            except ValueError as e:
                print("error: %s" % e, file=sys.stderr)
                return 1
            return 0
        else:
            rows = open_leads(conn, args.limit, args.status)
        if args.json:
            print(json.dumps([dict(r) for r in rows]))
        else:
            for r in rows:
                print("#%d [p%s/%s] %s" % (r["id"], r["priority"], r["status"], r["title"]))
        return 0
    if args.cmd == "tool":
        if args.sub == "add":
            add_tool(conn, args.name, args.path, args.usage, args.test, args.task,
                     sha256=args.sha256, status=args.status)
            return 0
        if args.sub == "use":
            try:
                print(use_tool(conn, args.name))
            except ValueError as e:
                print("error: %s" % e, file=sys.stderr)
                return 1
            return 0
        rows = (find_tools(conn, args.query) if args.sub == "find"
                else graduate_candidates(conn, args.min_uses))
        if args.json:
            print(json.dumps([dict(r) for r in rows]))
        else:
            for r in rows:
                print("%s [%s/uses=%s] %s: %s" % (r["name"], r["status"], r["uses"],
                                                  r["path"], r["usage"]))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
