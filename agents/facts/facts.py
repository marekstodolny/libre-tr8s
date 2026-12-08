#!/usr/bin/env python3
"""facts: a small SQLite-backed store of research facts, tasks, leads and tools (stdlib only)."""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shlex
import sqlite3
import subprocess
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


def update_task(conn, task_id, *, tokens_in=None, tokens_out=None, cost=None, status=None,
                t3_thread_id=None, _commit=True):
    """Set only the passed (non-None) fields on a task; ValueError on unknown id."""
    if conn.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone() is None:
        raise ValueError("unknown task %r" % (task_id,))
    fields = [("tokens_in", tokens_in), ("tokens_out", tokens_out), ("cost", cost),
              ("status", status), ("t3_thread_id", t3_thread_id)]
    fields = [(c, v) for c, v in fields if v is not None]
    if fields:
        conn.execute("UPDATE tasks SET %s WHERE id=?" % ", ".join(c + "=?" for c, _ in fields),
                     [v for _, v in fields] + [task_id])
    if _commit:
        conn.commit()


FACT_KINDS = ("finding", "symbol", "hypothesis", "refutation", "dead-end", "note",
              "question", "answer", "summary", "handoff")


def add_fact(conn, subject, body, task_id, author_role, author_provider=None, author_model=None,
             kind="finding", evidence=None, confidence="medium", fw_version=None,
             local_only=False, tags=None, relates_to=None, supersedes=None, _commit=True):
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
    if _commit:
        conn.commit()
    return cur.lastrowid


def _like_escape(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_ADDR_RE = re.compile(r"0x[0-9a-fA-F]+")


def _addr_set(*texts):
    """The set of hex addresses (as ints) mentioned across the given texts."""
    return {int(m, 16) for t in texts for m in _ADDR_RE.findall(t or "")}


def _substring_matches(conn, subject, body, limit):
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


def similar_facts(conn, subject, body, fw_version=None, limit=3, min_shared_addrs=2):
    """Likely duplicates of (subject, body), newest first. Two signals, unioned:
    a subject/body substring match (as before), and -- only within the same fw_version, since
    addresses are fw-specific -- at least `min_shared_addrs` hex addresses in common. The second
    is what catches two reports of the same code region that are worded differently."""
    out = {r["id"]: r for r in _substring_matches(conn, subject, body, limit * 3)}
    want = _addr_set(subject, body)
    if fw_version and len(want) >= min_shared_addrs:
        for r in conn.execute("SELECT * FROM facts WHERE fw_version=? ORDER BY id DESC",
                              (fw_version,)).fetchall():
            if r["id"] not in out and \
                    len(want & _addr_set(r["subject"], r["body"])) >= min_shared_addrs:
                out[r["id"]] = r
    return sorted(out.values(), key=lambda r: r["id"], reverse=True)[:limit]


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


def correction_for(conn, fact_id):
    """A short note when a fact has been overridden or reviewed, else None. The store is
    append-only: a stale body stays on the row, so a reader must see the correction with it.
    Superseded -> names the superseding fact; otherwise the latest review verdict + note."""
    sup = conn.execute("SELECT id FROM facts WHERE supersedes=? AND id<>? ORDER BY id DESC"
                       " LIMIT 1", (fact_id, fact_id)).fetchone()
    if sup:
        return "superseded by #%d" % sup["id"]
    rv = conn.execute("SELECT verdict, note FROM reviews WHERE fact_id=? ORDER BY at DESC, id DESC"
                      " LIMIT 1", (fact_id,)).fetchone()
    if rv:
        return "review %s%s" % (rv["verdict"],
                                ": " + _one_line(rv["note"], 100) if rv["note"] else "")
    return None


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
             parent_lead=None, source_fact=None, hops=0, status="proposed",
             within_hops=2, min_priority=3, _commit=True):
    """Insert a lead; returns its id. A child lead (parent set, hops<=within_hops,
    priority>=min_priority) is auto-promoted to 'ready'. The thresholds are caller-supplied
    (default 2/3, matching roles.toml [auto_ready]); a direct caller may also pass
    status='ready' explicitly."""
    if (status == "proposed" and parent_lead is not None
            and hops <= within_hops and priority >= min_priority):
        status = "ready"
    cur = conn.execute(
        "INSERT INTO leads (title, why_interesting, cheapest_next_test, parent_lead,"
        " source_fact, status, priority, hops, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (title, why_interesting, cheapest_next_test, parent_lead, source_fact, status,
         priority, hops, now_iso()),
    )
    if _commit:
        conn.commit()
    return cur.lastrowid


def claim_leads(conn, limit, spend_today=0.0, daily_cap=None, task_id=None):
    """Atomically claim up to `limit` ready leads (priority desc, oldest first).

    One UPDATE ... WHERE id IN (SELECT ...) RETURNING statement: SQLite's write lock makes
    it indivisible, so concurrent callers never claim the same lead.
    """
    if limit is None or limit <= 0:
        return []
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


def add_tool(conn, name, path, usage, test_cmd, author_task, sha256=None, status="scratch",
             _commit=True):
    """Register or update a tool by name (uses is preserved on update)."""
    if sha256 is None and path and os.path.isfile(path):
        with open(path, "rb") as f:
            sha256 = hashlib.sha256(f.read()).hexdigest()
    ctx = conn if _commit else contextlib.nullcontext()
    with ctx:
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


CONFIDENCES = ("low", "medium", "high")
DIGEST_MAX = 25
TRIAGE_MAX = 8


def _one_line(text, n=80):
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[:n - 3] + "..."


def lint_facts(conn, task_id=None):
    """DB-internal consistency checks; returns a list of problem strings ([] when clean)."""
    sql, params = "SELECT * FROM facts", []
    if task_id is not None:
        sql += " WHERE task_id=?"
        params.append(task_id)
    problems = []
    for r in conn.execute(sql + " ORDER BY id", params).fetchall():
        tag = "#%d (%s)" % (r["id"], r["subject"])
        ev = r["evidence"]
        if r["kind"] in ("finding", "symbol") and not (ev or "").strip():
            problems.append("%s: %s has empty evidence" % (tag, r["kind"]))
            if r["confidence"] == "high":
                problems.append("%s: high confidence with no evidence -- add a basis or cap lower" % tag)
        if ev:
            try:
                parsed = json.loads(ev)
            except ValueError:
                problems.append("%s: evidence is not valid JSON" % tag)
            else:
                if not isinstance(parsed, dict) or "command" not in parsed:
                    problems.append("%s: evidence lacks 'command' key" % tag)
        if r["kind"] not in FACT_KINDS:
            problems.append("%s: kind %r out of range" % (tag, r["kind"]))
        if r["confidence"] is not None and r["confidence"] not in CONFIDENCES:
            problems.append("%s: confidence %r out of range" % (tag, r["confidence"]))
        for col in ("relates_to", "supersedes"):
            ref = r[col]
            if ref is not None and conn.execute("SELECT 1 FROM facts WHERE id=?",
                                                (ref,)).fetchone() is None:
                problems.append("%s: %s points to missing fact #%s" % (tag, col, ref))
        # runner extends: file-bounds check

    # Symbol observations have no mandatory evidence, so an address->meaning claim can land
    # with no basis at all. Flag the ones a consumer cannot check: neither evidence nor a
    # reasoning note. (resolve_symbol surfaces the same thinness to the next worker.)
    sql2, p2 = "SELECT * FROM symbol_observations", []
    if task_id is not None:
        sql2 += " WHERE task_id=?"
        p2.append(task_id)
    for o in conn.execute(sql2 + " ORDER BY id", p2).fetchall():
        addr = o["address"]
        addr_s = ("0x%08x" % addr) if isinstance(addr, int) else repr(addr)
        otag = "sym#%d (%s %s)" % (o["id"], addr_s, o["name"])
        if not isinstance(addr, int):
            problems.append("%s: observation has no address" % otag)
        has_ev = bool((o["evidence"] or "").strip())
        has_note = bool((o["note"] or "").strip())
        if not has_ev and not has_note:
            problems.append("%s: no evidence and no reasoning note -- record how it was concluded" % otag)
        elif not has_ev and o["confidence"] == "high":
            problems.append("%s: high confidence but reasoning only, no re-runnable evidence -- cap lower" % otag)
    return problems


def digest(conn, task_id):
    """Capped one-screen summary of a task's facts, newest first."""
    rows = conn.execute("SELECT * FROM facts WHERE task_id=? ORDER BY id DESC",
                        (task_id,)).fetchall()
    lines = ["Digest for %s: %d facts" % (task_id, len(rows))]
    for r in rows[:DIGEST_MAX]:
        corr = correction_for(conn, r["id"])
        lines.append("%s \u00b7 %s \u00b7 %s \u00b7 %s%s" % (
            r["subject"], r["kind"], fact_status(conn, r["id"]), _one_line(r["body"]),
            "  \u2190 %s" % corr if corr else ""))
    if len(rows) > DIGEST_MAX:
        lines.append("... %d more (facts search --task %s --all)" % (len(rows) - DIGEST_MAX,
                                                                   task_id))
    return "\n".join(lines)


def triage(conn, lead_limit=10):
    """Four short sections: open questions, proposed leads, facts needing checks, spend today."""
    lines = ["== Open questions =="]
    qs = conn.execute(
        "SELECT * FROM facts q WHERE q.kind='question' AND NOT EXISTS ("
        " SELECT 1 FROM facts a WHERE a.kind='answer' AND a.relates_to=q.id)"
        " ORDER BY q.id DESC").fetchall()
    lines += ["#%d %s: %s" % (r["id"], r["subject"], _one_line(r["body"])) for r in qs[:TRIAGE_MAX]]
    if len(qs) > TRIAGE_MAX:
        lines.append("... %d more" % (len(qs) - TRIAGE_MAX))
    if not qs:
        lines.append("(none)")
    lines.append("== Proposed leads ==")
    leads = open_leads(conn, lead_limit)
    lines += ["#%d [p%s] %s" % (r["id"], r["priority"], r["title"]) for r in leads] or ["(none)"]
    lines.append("== Facts needing checks ==")
    cand = conn.execute(
        "SELECT f.*, (SELECT COUNT(*) FROM facts d WHERE d.relates_to=f.id AND d.id<>f.id)"
        " AS indeg FROM facts f WHERE f.kind IN ('finding','symbol')"
        " ORDER BY indeg DESC, f.id DESC").fetchall()
    cand = [r for r in cand if fact_status(conn, r["id"]) == "unreviewed"]
    lines += ["#%d [%s] %s (in-degree %d)" % (r["id"], r["kind"], r["subject"], r["indeg"])
              for r in cand[:TRIAGE_MAX]]
    if len(cand) > TRIAGE_MAX:
        lines.append("... %d more" % (len(cand) - TRIAGE_MAX))
    if not cand:
        lines.append("(none)")
    lines.append("== Spend today ==")
    lines.append("%.2f" % spend_today(conn))
    return "\n".join(lines)


def export_clean(conn, task_id=None):
    """Confirmed, non-local_only facts; ONLY subject, body, fw_version, review_note."""
    sql, params = "SELECT * FROM facts WHERE local_only=0", []
    if task_id is not None:
        sql += " AND task_id=?"
        params.append(task_id)
    out = []
    for r in conn.execute(sql + " ORDER BY id", params).fetchall():
        if r["local_only"] or fact_status(conn, r["id"]) != "confirmed":
            continue
        rv = conn.execute("SELECT note FROM reviews WHERE fact_id=? AND verdict='confirmed'"
                          " ORDER BY at DESC, id DESC LIMIT 1", (r["id"],)).fetchone()
        out.append({"subject": r["subject"], "body": r["body"], "fw_version": r["fw_version"],
                    "review_note": rv["note"] if rv else None})
    return out


# ---- symbol observations: append-only address->meaning, resolved by consensus on read ----
SYMBOL_KINDS = ("func", "mmio", "data", "veneer", "string", "const", "other")
_CONF_RANK = {"low": 0, "medium": 1, "high": 2}


def add_observation(conn, fw_version, address, name, *, kind="other", purpose=None,
                    confidence="medium", evidence=None, note=None, task_id=None,
                    author_role=None, author_provider=None, author_model=None, _commit=True):
    """Record one agent's claim about one address. Append-only and non-unique: another claim
    about the same address is a new row, never an overwrite. Returns the observation id."""
    if kind not in SYMBOL_KINDS:
        raise ValueError("invalid symbol kind %r (allowed: %s)" % (kind, ", ".join(SYMBOL_KINDS)))
    cur = conn.execute(
        "INSERT INTO symbol_observations (fw_version, address, name, kind, purpose, confidence,"
        " evidence, note, task_id, author_role, author_provider, author_model, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (fw_version, address, name, kind, purpose, confidence, evidence, note, task_id,
         author_role, author_provider, author_model, now_iso()))
    if _commit:
        conn.commit()
    return cur.lastrowid


def resolve_symbol(conn, fw_version, address):
    """The current best name for one address, derived from its observations: most observations
    agreeing on a name wins, ties broken by highest confidence then recency (for a static image,
    agreement and confidence mean more than who wrote last). `contested` flags any disagreement;
    `candidates` carries the full distribution. None if the address is unobserved."""
    rows = conn.execute("SELECT * FROM symbol_observations WHERE fw_version=? AND address=?",
                        (fw_version, address)).fetchall()
    if not rows:
        return None
    by = {}
    for r in rows:
        g = by.setdefault(r["name"], {"count": 0, "conf": -1, "at": "", "kind": None, "ev": False})
        g["count"] += 1
        g["conf"] = max(g["conf"], _CONF_RANK.get(r["confidence"], 0))
        # Does any observation of this name carry a re-runnable basis (evidence or a
        # reasoning note)? A name agreed by many claims but backed by none is a shared
        # guess, not a derivation -- the consumer is told so it can re-derive.
        if (r["evidence"] or "").strip() or (r["note"] or "").strip():
            g["ev"] = True
        if (r["created_at"] or "") >= g["at"]:
            g["at"], g["kind"] = r["created_at"] or "", r["kind"]
    ranked = sorted(by.items(), key=lambda kv: (kv[1]["count"], kv[1]["conf"], kv[1]["at"]),
                    reverse=True)
    name, g = ranked[0]
    return {"fw_version": fw_version, "address": address, "name": name, "kind": g["kind"],
            "count": g["count"], "total": len(rows), "contested": len(by) > 1,
            "evidenced": g["ev"],
            "candidates": [{"name": n, "count": v["count"]} for n, v in ranked]}


def resolve_all(conn, fw_version):
    """resolve_symbol for every observed address of a fw_version, ascending by address."""
    addrs = conn.execute(
        "SELECT DISTINCT address FROM symbol_observations WHERE fw_version=? ORDER BY address",
        (fw_version,)).fetchall()
    return [resolve_symbol(conn, fw_version, r["address"]) for r in addrs]


def list_observations(conn, fw_version, address=None):
    sql, params = "SELECT * FROM symbol_observations WHERE fw_version=?", [fw_version]
    if address is not None:
        sql += " AND address=?"
        params.append(address)
    return conn.execute(sql + " ORDER BY address, id", params).fetchall()


# ---- evidence verification (manager-side; re-runs a fact's own evidence) ----
# argv[0] basenames we are willing to re-execute: deterministic analysis tools only.
# Anything else is reported and SKIPPED, never run. A reproduction runs on the host with
# shell=False, so the command must also be free of shell metacharacters (checked apart).
SAFE_DIRECT = frozenset((
    "sha256sum", "shasum", "md5sum",
    "llvm-objdump", "objdump", "arm-none-eabi-objdump",
))
SAFE_PY = frozenset(("python", "python3", "python3.11", "python3.12", "python3.13"))
# A python reproduction may run only one of our own scripts, under these repo subtrees.
PY_SCRIPT_ROOTS = ("src", os.path.join("local", "agents", "tools"))
_SHELL_META = re.compile(r"[;&|`$><\\\n()]")


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _digest_sha_hex(digest):
    """The 64-hex sha256 a digest string pins, or None if it is not a sha256 form.
    Accepts 'sha256:<hex>', 'sha256 <hex>', 'sha-256 <hex>', or a bare 64-hex token;
    rejects free-form text so we only auto-compare true stdout/file hashes."""
    if not digest:
        return None
    m = re.fullmatch(r"(?:sha-?256[:\s]+)?([0-9a-fA-F]{64})", digest.strip())
    return m.group(1).lower() if m else None


def _resolve_input(path, repo_root, artifacts_dir):
    if not path:
        return None
    cands = [path, os.path.join(repo_root, path)]
    if artifacts_dir:
        cands.append(os.path.join(artifacts_dir, path))
    return next((c for c in cands if os.path.isfile(c)), None)


def _command_reproducible(command, repo_root):
    """(argv, None) if the command may be re-run as-is, else (None, reason)."""
    if _SHELL_META.search(command):
        return None, "command uses shell features; check by hand"
    try:
        argv = shlex.split(command)
    except ValueError as e:
        return None, "command does not parse: %s" % e
    if not argv:
        return None, "empty command"
    base = os.path.basename(argv[0])
    if base in SAFE_DIRECT:
        return argv, None
    if base in SAFE_PY:
        script = next((a for a in argv[1:] if not a.startswith("-")), None)
        if script is None:
            return None, "python command names no script"
        real = os.path.realpath(script if os.path.isabs(script)
                                else os.path.join(repo_root, script))
        roots = [os.path.realpath(os.path.join(repo_root, r)) for r in PY_SCRIPT_ROOTS]
        if not any(real == r or real.startswith(r + os.sep) for r in roots):
            return None, "python script is not one of our repo tools: %s" % script
        if not os.path.isfile(real):
            return None, "python script not found: %s" % script
        return argv, None
    return None, "tool %r is not in the reproduce allowlist" % base


def verify_evidence(conn, fact_id, repo_root, artifacts_dir=None, run=False, timeout=120):
    """Reproduce a fact's evidence; return a report dict (never raises on bad evidence).

    input  : sha256(input_file) vs input_checksum -- always, cheap, safe.
    output : re-run command (only with run=True, only an allowlisted command) and compare
             sha256(stdout) vs output_digest -- only when output_digest is a sha256 form.
    verdict: FAIL on any mismatch; PASS when input OK and output MATCH; PARTIAL when only
             one side could be checked; SKIP when nothing was checkable."""
    row = show_fact(conn, fact_id)  # raises ValueError on unknown id
    rep = {"fact": fact_id, "subject": row["subject"], "input": "n/a", "output": "n/a",
           "verdict": "SKIP", "detail": []}
    try:
        ev = json.loads(row["evidence"]) if row["evidence"] else {}
    except (ValueError, TypeError):
        ev = {}
        rep["detail"].append("evidence is not valid JSON")
    if not isinstance(ev, dict):
        ev = {}
    fail = False
    exp = _digest_sha_hex(ev.get("input_checksum"))
    if ev.get("input_file") and exp:
        path = _resolve_input(ev["input_file"], repo_root, artifacts_dir)
        if path is None:
            rep["input"] = "MISSING"
            rep["detail"].append("input_file not found: %s" % ev["input_file"])
        elif _sha256_file(path) == exp:
            rep["input"] = "OK"
        else:
            rep["input"] = "MISMATCH"
            rep["detail"].append("input sha256 expected %s got %s" % (exp, _sha256_file(path)))
            fail = True
    elif ev.get("input_file") and ev.get("input_checksum"):
        rep["input"] = "SKIP"
        rep["detail"].append("input_checksum is not a sha256 (%r)" % ev["input_checksum"])
    cmd, out_exp = ev.get("command"), _digest_sha_hex(ev.get("output_digest"))
    if cmd and out_exp:
        argv, reason = _command_reproducible(cmd, repo_root)
        if argv is None:
            rep["output"] = "SKIP"
            rep["detail"].append("output not reproduced: %s" % reason)
        elif not run:
            rep["output"] = "NOT-RUN"
            rep["detail"].append("re-run held; pass --run to execute the allowlisted command")
        else:
            try:
                proc = subprocess.run(argv, cwd=repo_root, capture_output=True, timeout=timeout)
            except (OSError, subprocess.SubprocessError) as e:
                rep["output"] = "ERROR"
                rep["detail"].append("re-run failed: %s" % e)
            else:
                got = hashlib.sha256(proc.stdout).hexdigest()
                if got == out_exp:
                    rep["output"] = "MATCH"
                else:
                    rep["output"] = "MISMATCH"
                    rep["detail"].append("stdout sha256 expected %s got %s (rc=%d)"
                                         % (out_exp, got, proc.returncode))
                    fail = True
    elif cmd and ev.get("output_digest"):
        rep["output"] = "SKIP"
        rep["detail"].append("output_digest is free-form, not a sha256 of stdout")
    if fail:
        rep["verdict"] = "FAIL"
    elif rep["input"] == "OK" and rep["output"] == "MATCH":
        rep["verdict"] = "PASS"
    elif rep["input"] == "OK" or rep["output"] == "MATCH":
        rep["verdict"] = "PARTIAL"
    return rep


REPLY_REQUIRED = ("summary", "facts", "leads", "dead_ends", "tools", "budget")


def _normalize_reply(reply):
    """Coerce the common shapes a flaky model returns into what the schema wants,
    WITHOUT loosening it. Workers routinely emit the narrative sections -- dead_ends
    and leads -- as bare strings, or omit a list section entirely; the strict check
    then rejects the whole reply and loses the facts with it. Here a string item in
    dead_ends/leads becomes its required object, and a missing or string list section
    becomes a list. facts and tools stay strict (they carry structured data worth
    rejecting on). Returns a new dict; the caller's object is left untouched."""
    if not isinstance(reply, dict):
        return reply
    reply = dict(reply)
    for sect in ("facts", "leads", "dead_ends", "tools"):
        v = reply.get(sect)
        if v is None:
            reply[sect] = []
        elif isinstance(v, str):
            reply[sect] = [v] if v.strip() else []
    de = reply.get("dead_ends")
    if isinstance(de, list):
        reply["dead_ends"] = [
            {"subject": (s.strip().split("\n")[0][:60] or "dead end"), "body": s}
            if isinstance(s, str) else s
            for s in de
        ]
    ld = reply.get("leads")
    if isinstance(ld, list):
        reply["leads"] = [{"title": s} if isinstance(s, str) else s for s in ld]
    return reply


def _validate_reply(reply):
    """Structural check of a worker reply; ValueError naming the first problem."""
    if not isinstance(reply, dict):
        raise ValueError("reply must be a JSON object")
    for k in REPLY_REQUIRED:
        if k not in reply:
            raise ValueError("reply missing required key %r" % k)
    # Required keys per section mirror reply.schema.json. A tool needs only name+path there;
    # usage/test_cmd are optional (an incidental tool -- rizin, objdump -- carries no registered
    # test). Over-requiring them here rejected the whole reply and lost every fact and lead with
    # it, so keep this list in step with the schema.
    for sect, req in (("facts", ("subject", "kind", "body")), ("leads", ("title",)),
                      ("dead_ends", ("subject", "body")),
                      ("tools", ("name", "path"))):
        if not isinstance(reply[sect], list):
            raise ValueError("reply %r must be a list" % sect)
        for i, item in enumerate(reply[sect]):
            if not isinstance(item, dict):
                raise ValueError("%s[%d] must be an object" % (sect, i))
            for k in req:
                if k not in item:
                    raise ValueError("%s[%d] missing required key %r" % (sect, i, k))
    for i, item in enumerate(reply["facts"]):
        if item.get("tags") is not None and not isinstance(item["tags"], list):
            raise ValueError("facts[%d] 'tags' must be a list" % i)
        if item["kind"] not in FACT_KINDS:
            raise ValueError("facts[%d] invalid kind %r (allowed: %s)"
                             % (i, item["kind"], ", ".join(FACT_KINDS)))


def parse_reply_text(text):
    """Parse a worker reply that is a JSON object, tolerating the common ways a
    model wraps it: a ```json ... ``` (or bare ```) fence, or leading/trailing
    prose around the object. Tries, in order, the text as-is, the first fenced
    block, then the first {...} span. The ingest schema check downstream rejects
    a wrong extraction, so leniency here cannot smuggle in malformed rows.
    Raises ValueError if nothing parses to an object."""
    s = (text or "").strip()
    candidates = [s]
    m = re.search(r"```[^\n`]*\n(.*?)```", s, re.DOTALL)
    if m:
        candidates.append(m.group(1).strip())
    i, j = s.find("{"), s.rfind("}")
    if 0 <= i < j:
        candidates.append(s[i:j + 1])
    for c in candidates:
        try:
            obj = json.loads(c)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    raise ValueError(
        "reply is not a JSON object (tried raw, code-fence and brace extraction)")


def ingest_reply(conn, task_id, reply, *, author_role, author_provider=None, author_model=None,
                 within_hops=2, min_priority=3, cost=None, tokens_in=None, tokens_out=None):
    """Map a worker's structured reply into fact/lead/tool/dead-end rows under task_id.

    The whole reply is validated before anything is written. Not idempotent: ingesting the
    same reply twice duplicates rows. Returns a count summary."""
    reply = _normalize_reply(reply)
    _validate_reply(reply)
    if conn.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone() is None:
        raise ValueError("unknown task %r" % (task_id,))
    who = dict(author_provider=author_provider, author_model=author_model)

    def ev(item):
        return json.dumps(item["evidence"]) if item.get("evidence") else None

    # Adders self-commit by default; _commit=False defers so the whole reply is one transaction.
    linked = 0
    try:
        for it in reply["facts"]:
            rel = it.get("relates_to")
            if rel is None:  # auto-link a worded-differently duplicate instead of orphaning it
                dup = similar_facts(conn, it["subject"], it["body"],
                                    fw_version=it.get("fw_version"), limit=1)
                if dup:
                    rel = dup[0]["id"]
                    linked += 1
            add_fact(conn, it["subject"], it["body"], task_id, author_role, kind=it["kind"],
                     evidence=ev(it), confidence=it.get("confidence") or "medium",
                     fw_version=it.get("fw_version"), local_only=bool(it.get("local_only")),
                     tags=",".join(it.get("tags") or []) or None,
                     relates_to=rel, _commit=False, **who)
        for it in reply["dead_ends"]:
            add_fact(conn, it["subject"], it["body"], task_id, author_role, kind="dead-end",
                     evidence=ev(it), _commit=False, **who)
        handoff, question = reply.get("handoff"), reply.get("question")
        if handoff:
            add_fact(conn, "handoff", handoff, task_id, author_role, kind="handoff",
                     _commit=False, **who)
        if question:
            add_fact(conn, "question", question, task_id, author_role, kind="question",
                     _commit=False, **who)
        for it in reply["leads"]:
            prio = it.get("priority")
            add_lead(conn, it["title"], it.get("why_interesting"), it.get("cheapest_next_test"),
                     3 if prio is None else prio, it.get("parent_lead"), hops=1,
                     within_hops=within_hops, min_priority=min_priority, _commit=False)
        for it in reply["tools"]:
            add_tool(conn, it["name"], it["path"], it.get("usage"), it.get("test_cmd"), task_id,
                     _commit=False)
        if cost is not None or tokens_in is not None or tokens_out is not None:
            update_task(conn, task_id, cost=cost, tokens_in=tokens_in, tokens_out=tokens_out,
                        _commit=False)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {"facts": len(reply["facts"]), "leads": len(reply["leads"]),
            "tools": len(reply["tools"]), "dead_ends": len(reply["dead_ends"]),
            "handoff": 1 if handoff else 0, "question": 1 if question else 0,
            "linked": linked}


def _line(r, note=None):
    base = "#%d [%s/%s] %s: %s" % (r["id"], r["kind"], r["status"], r["subject"],
                                   " ".join((r["snippet"] if "snippet" in r.keys()
                                             else r["body"] or "").split()))
    return base + ("  ← %s" % note if note else "")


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
    tu = tsub.add_parser("update", help="record cost/tokens/status/thread on a task")
    tu.add_argument("task_id")
    tu.add_argument("--tokens-in", type=int)
    tu.add_argument("--tokens-out", type=int)
    tu.add_argument("--cost", type=float)
    tu.add_argument("--status")
    tu.add_argument("--thread", dest="t3_thread_id")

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
    la.add_argument("--within-hops", type=int, default=2,
                    help="auto-ready a child lead only if hops <= this")
    la.add_argument("--min-priority", type=int, default=3,
                    help="auto-ready a child lead only if priority >= this")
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
    ig = sub.add_parser("ingest", help="ingest a worker reply (JSON) into rows")
    ig.add_argument("--task", required=True)
    ig.add_argument("--reply", required=True, help="reply JSON file, or - for stdin")
    ig.add_argument("--role", required=True)
    ig.add_argument("--provider")
    ig.add_argument("--model")
    ig.add_argument("--within-hops", type=int, default=2)
    ig.add_argument("--min-priority", type=int, default=3)
    ig.add_argument("--cost", type=float)
    ig.add_argument("--tokens-in", type=int)
    ig.add_argument("--tokens-out", type=int)
    ig.add_argument("--json", action="store_true")
    li = sub.add_parser("lint", help="DB-internal consistency checks; exit 1 if any")
    li.add_argument("--task")
    di = sub.add_parser("digest", help="one-screen summary of a task's facts")
    di.add_argument("--task", required=True)
    sub.add_parser("triage", help="open questions, leads, unchecked facts, spend")
    ex = sub.add_parser("export", help="export confirmed facts")
    ex.add_argument("--clean", action="store_true", help="required: confirmed, non-local-only")
    ex.add_argument("--task")
    ex.add_argument("--json", action="store_true")
    ve = sub.add_parser("verify-evidence",
                        help="re-run a fact's evidence and compare digests (manager-side)")
    ve.add_argument("--fact", type=int, required=True)
    ve.add_argument("--repo-root", default=os.getcwd(),
                    help="root the evidence paths/commands resolve against (default: cwd)")
    ve.add_argument("--artifacts-dir", default=None,
                    help="extra base for input_file lookup, e.g. an out-of-tree artifacts dir")
    ve.add_argument("--run", action="store_true",
                    help="actually re-execute the command (allowlisted tools only)")
    ve.add_argument("--timeout", type=int, default=120)
    ve.add_argument("--json", action="store_true")
    sy = sub.add_parser("symbol",
                        help="address->meaning observations (append-only, resolved by consensus)")
    sysub = sy.add_subparsers(dest="sub", required=True)
    so = sysub.add_parser("observe", help="record one agent's claim about one address")
    so.add_argument("--fw", required=True)
    so.add_argument("--addr", required=True, help="hex address, e.g. 0x60000000")
    so.add_argument("--name", required=True)
    so.add_argument("--kind", default="other", help="func|mmio|data|veneer|string|const|other")
    so.add_argument("--purpose", help="what the address does, in your words")
    so.add_argument("--confidence", default="medium")
    so.add_argument("--evidence")
    so.add_argument("--note")
    so.add_argument("--task")
    so.add_argument("--role", help="author role")
    so.add_argument("--provider")
    so.add_argument("--model")
    sr = sysub.add_parser("resolve", help="current best name per address (consensus of claims)")
    sr.add_argument("--fw", required=True)
    sr.add_argument("--addr", help="hex address; omit for every observed address")
    sr.add_argument("--json", action="store_true")
    sl = sysub.add_parser("list", help="raw observations for a fw (optionally one address)")
    sl.add_argument("--fw", required=True)
    sl.add_argument("--addr")
    sl.add_argument("--json", action="store_true")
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
    if args.cmd == "task" and args.sub == "update":
        try:
            update_task(conn, args.task_id, tokens_in=args.tokens_in,
                        tokens_out=args.tokens_out, cost=args.cost, status=args.status,
                        t3_thread_id=args.t3_thread_id)
        except ValueError as e:
            print("error: %s" % e, file=sys.stderr)
            return 1
        return 0
    if args.cmd == "fact" and args.sub == "add":
        if not args.new and args.relates_to is None:
            rows = similar_facts(conn, args.subject, args.body, fw_version=args.fw)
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
            print(_line(r, correction_for(conn, r["id"])))
        return 0
    if args.cmd == "show":
        try:
            r = show_fact(conn, args.id)
        except ValueError as e:
            print("error: %s" % e, file=sys.stderr)
            return 1
        corr = correction_for(conn, args.id)
        if args.json:
            print(json.dumps({**dict(r), "correction": corr}))
        else:
            for k in r.keys():
                print("%s: %s" % (k, r[k]))
            if corr:
                print("correction: %s" % corr)
        return 0
    if args.cmd == "subject":
        rows = facts_for_subject(conn, args.key)
        if args.json:
            print(json.dumps({"count": len(rows), "results": [dict(r) for r in rows]}))
        else:
            print("%d facts for %s" % (len(rows), args.key))
            for r in rows:
                print(_line(r, correction_for(conn, r["id"])))
        return 0
    if args.cmd == "lead":
        if args.sub == "add":
            print(add_lead(conn, args.title, args.why, args.test, args.priority, args.parent,
                           args.source_fact, args.hops, args.status,
                           within_hops=args.within_hops, min_priority=args.min_priority))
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
    if args.cmd == "ingest":
        try:
            if args.reply == "-":
                raw = sys.stdin.read()
            else:
                with open(args.reply) as f:
                    raw = f.read()
            reply = parse_reply_text(raw)
            out = ingest_reply(conn, args.task, reply, author_role=args.role,
                               author_provider=args.provider, author_model=args.model,
                               within_hops=args.within_hops, min_priority=args.min_priority,
                               cost=args.cost, tokens_in=args.tokens_in,
                               tokens_out=args.tokens_out)
        except (ValueError, OSError, TypeError, sqlite3.Error) as e:  # JSONDecodeError is a ValueError
            print("error: %s" % e, file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(out))
        else:
            print(" ".join("%s=%d" % kv for kv in out.items()))
        return 0
    if args.cmd == "lint":
        problems = lint_facts(conn, args.task)
        for m in problems:
            print(m)
        return 1 if problems else 0
    if args.cmd == "digest":
        print(digest(conn, args.task))
        return 0
    if args.cmd == "triage":
        print(triage(conn))
        return 0
    if args.cmd == "export":
        if not args.clean:
            print("error: export requires --clean", file=sys.stderr)
            return 1
        rows = export_clean(conn, args.task)
        if args.json:
            print(json.dumps(rows))
        else:
            for r in rows:
                print("%s [fw %s]: %s%s" % (r["subject"], r["fw_version"] or "-", r["body"],
                                           " (review: %s)" % r["review_note"]
                                           if r["review_note"] else ""))
        return 0
    if args.cmd == "verify-evidence":
        try:
            rep = verify_evidence(conn, args.fact, os.path.abspath(args.repo_root),
                                  artifacts_dir=args.artifacts_dir, run=args.run,
                                  timeout=args.timeout)
        except ValueError as e:
            print("error: %s" % e, file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(rep))
        else:
            print("fact #%d [%s]" % (rep["fact"], rep["subject"]))
            print("  input:  %s" % rep["input"])
            print("  output: %s" % rep["output"])
            for d in rep["detail"]:
                print("  - %s" % d)
            print("  verdict: %s" % rep["verdict"])
        return 1 if rep["verdict"] == "FAIL" else 0
    if args.cmd == "symbol":
        try:
            addr = int(args.addr, 16) if getattr(args, "addr", None) else None
        except ValueError:
            print("error: --addr must be hex (e.g. 0x60000000)", file=sys.stderr)
            return 1
        if args.sub == "observe":
            try:
                oid = add_observation(conn, args.fw, addr, args.name, kind=args.kind,
                                      purpose=args.purpose, confidence=args.confidence,
                                      evidence=args.evidence, note=args.note, task_id=args.task,
                                      author_role=args.role, author_provider=args.provider,
                                      author_model=args.model)
            except (ValueError, sqlite3.Error) as e:
                print("error: %s" % e, file=sys.stderr)
                return 1
            print(oid)
            return 0
        if args.sub == "resolve":
            res = [r for r in ([resolve_symbol(conn, args.fw, addr)] if addr is not None
                               else resolve_all(conn, args.fw)) if r]
            if args.json:
                print(json.dumps(res))
            else:
                for r in res:
                    mark = (" CONTESTED %s" % json.dumps(r["candidates"])) if r["contested"] else ""
                    # A consensus with no evidence or reasoning behind it is a guess to
                    # re-derive, not a fact to build on.
                    thin = "" if r.get("evidenced", True) else " [no-evidence: re-derive before relying]"
                    print("0x%08x %s [%s] %d/%d%s%s" % (r["address"], r["name"], r["kind"],
                                                        r["count"], r["total"], mark, thin))
            return 0
        rows = list_observations(conn, args.fw, addr)
        if args.json:
            print(json.dumps([dict(r) for r in rows]))
        else:
            for r in rows:
                print("0x%08x %s [%s] (%s, %s) %s" % (
                    r["address"], r["name"], r["kind"], r["confidence"],
                    r["author_role"] or "?", _one_line(r["purpose"] or "")))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
