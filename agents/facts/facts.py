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
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
