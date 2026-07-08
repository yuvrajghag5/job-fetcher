#!/usr/bin/env python3
r"""SQLite state store for the job-fetcher skill.

Holds every fetched job and its position in the application lifecycle. All other
scripts (fetch.py, track.py) import from here so the schema lives in one place.

Status lifecycle (see VALID_TRANSITIONS):

    NEW -> RANKED -> APPROVED -> TAILORED -> APPLIED -> RESPONSE
                  \-> SKIPPED                        \-> REJECTED
                                                     \-> GHOSTED

  NEW       just fetched, not yet scored by Claude
  RANKED    Claude scored it (score + reasons stored)
  APPROVED  user approved it from the shortlist -> queue for tailoring
  SKIPPED   user rejected it at review (off-ramp, terminal)
  TAILORED  cv.md + cover_letter.md written for it
  APPLIED   user applied manually
  RESPONSE  employer replied / interview (terminal-ish)
  REJECTED  employer rejected after applying (terminal)
  GHOSTED   no reply after applying (terminal)

Standalone CLI (for testing):
    python db.py init                    # create the database
    python db.py list [STATUS]           # list jobs, optionally by status
    python db.py show <job_id>           # dump one job
    python db.py set-status <id> STATUS  # force a transition (validated)
    python db.py stats                   # counts per status
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

# --- paths -----------------------------------------------------------------

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB_PATH = os.path.join(SKILL_ROOT, "state", "jobs.db")

# --- status model ----------------------------------------------------------

NEW = "NEW"
RANKED = "RANKED"
APPROVED = "APPROVED"
SKIPPED = "SKIPPED"
TAILORED = "TAILORED"
APPLIED = "APPLIED"
RESPONSE = "RESPONSE"
REJECTED = "REJECTED"
GHOSTED = "GHOSTED"

STATUSES = [NEW, RANKED, APPROVED, SKIPPED, TAILORED, APPLIED, RESPONSE, REJECTED, GHOSTED]

VALID_TRANSITIONS = {
    NEW: [RANKED],
    RANKED: [APPROVED, SKIPPED],
    APPROVED: [TAILORED, SKIPPED],
    SKIPPED: [],
    TAILORED: [APPLIED, SKIPPED],
    APPLIED: [RESPONSE, REJECTED, GHOSTED],
    RESPONSE: [],
    REJECTED: [],
    GHOSTED: [],
}


class TransitionError(ValueError):
    """Raised when an illegal status transition is attempted."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- connection & schema ---------------------------------------------------

def connect(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            hash          TEXT NOT NULL UNIQUE,   -- dedup: source+company+title+location
            source        TEXT NOT NULL,          -- e.g. 'bundesagentur'
            external_id   TEXT,                   -- id from the source, if any
            title         TEXT NOT NULL,
            company       TEXT,
            location      TEXT,
            url           TEXT,
            description    TEXT,
            posted_date   TEXT,
            query_role    TEXT,                   -- which target_role surfaced it
            raw_json      TEXT,                   -- full normalized source payload
            status        TEXT NOT NULL DEFAULT 'NEW',
            score         INTEGER,                -- fit score 0-100 (set at RANKED)
            score_reasons TEXT,                   -- Claude's 2-4 reasons
            notes         TEXT,                   -- free-form tracking notes
            fetched_at    TEXT NOT NULL,
            updated_at    TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
        CREATE INDEX IF NOT EXISTS idx_jobs_score  ON jobs(score);

        -- audit trail of every status change (resumability / debugging)
        CREATE TABLE IF NOT EXISTS status_history (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id     INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
            from_status TEXT,
            to_status  TEXT NOT NULL,
            note       TEXT,
            changed_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


# --- writes ----------------------------------------------------------------

def insert_job(conn: sqlite3.Connection, job: dict) -> tuple[int | None, bool]:
    """Insert a normalized job dict. Returns (job_id, inserted?).

    Dedup is enforced by the UNIQUE hash column; a duplicate is a no-op that
    returns (existing_id, False). Expected keys: hash, source, title (required);
    external_id, company, location, url, description, posted_date, query_role,
    raw_json (optional).
    """
    ts = now_iso()
    try:
        cur = conn.execute(
            """
            INSERT INTO jobs (hash, source, external_id, title, company, location,
                              url, description, posted_date, query_role, raw_json,
                              status, fetched_at, updated_at)
            VALUES (:hash, :source, :external_id, :title, :company, :location,
                    :url, :description, :posted_date, :query_role, :raw_json,
                    'NEW', :ts, :ts)
            """,
            {
                "hash": job["hash"],
                "source": job["source"],
                "external_id": job.get("external_id"),
                "title": job["title"],
                "company": job.get("company"),
                "location": job.get("location"),
                "url": job.get("url"),
                "description": job.get("description"),
                "posted_date": job.get("posted_date"),
                "query_role": job.get("query_role"),
                "raw_json": job.get("raw_json"),
                "ts": ts,
            },
        )
        conn.commit()
        return cur.lastrowid, True
    except sqlite3.IntegrityError:
        row = conn.execute("SELECT id FROM jobs WHERE hash = ?", (job["hash"],)).fetchone()
        return (row["id"] if row else None), False


def set_status(conn: sqlite3.Connection, job_id: int, to_status: str,
               note: str | None = None, force: bool = False) -> None:
    """Move a job to a new status, validating the transition unless force=True."""
    if to_status not in STATUSES:
        raise TransitionError(f"unknown status {to_status!r}")
    row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise TransitionError(f"no job with id {job_id}")
    current = row["status"]
    if not force and to_status not in VALID_TRANSITIONS.get(current, []):
        raise TransitionError(
            f"illegal transition {current} -> {to_status} "
            f"(allowed: {VALID_TRANSITIONS.get(current, [])})"
        )
    ts = now_iso()
    conn.execute(
        "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
        (to_status, ts, job_id),
    )
    conn.execute(
        "INSERT INTO status_history (job_id, from_status, to_status, note, changed_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (job_id, current, to_status, note, ts),
    )
    conn.commit()


def set_score(conn: sqlite3.Connection, job_id: int, score: int,
              reasons: str, advance: bool = True) -> None:
    """Store a fit score + reasons; optionally advance NEW -> RANKED."""
    conn.execute(
        "UPDATE jobs SET score = ?, score_reasons = ?, updated_at = ? WHERE id = ?",
        (score, reasons, now_iso(), job_id),
    )
    conn.commit()
    if advance:
        cur = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if cur and cur["status"] == NEW:
            set_status(conn, job_id, RANKED, note="scored")


def add_note(conn: sqlite3.Connection, job_id: int, note: str) -> None:
    row = conn.execute("SELECT notes FROM jobs WHERE id = ?", (job_id,)).fetchone()
    prev = (row["notes"] + "\n") if row and row["notes"] else ""
    conn.execute(
        "UPDATE jobs SET notes = ?, updated_at = ? WHERE id = ?",
        (prev + f"[{now_iso()}] {note}", now_iso(), job_id),
    )
    conn.commit()


# --- reads -----------------------------------------------------------------

def get_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def jobs_by_status(conn: sqlite3.Connection, status: str | None = None) -> list[sqlite3.Row]:
    if status:
        return conn.execute(
            "SELECT * FROM jobs WHERE status = ? ORDER BY COALESCE(score,-1) DESC, id",
            (status,),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM jobs ORDER BY COALESCE(score,-1) DESC, id"
    ).fetchall()


def status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"
    ).fetchall()
    return {r["status"]: r["n"] for r in rows}


# --- CLI -------------------------------------------------------------------

def _fmt(row: sqlite3.Row) -> str:
    score = "--" if row["score"] is None else str(row["score"])
    return (f"[{row['id']:>3}] {row['status']:<8} score={score:>3}  "
            f"{(row['title'] or '')[:45]:<45}  {(row['company'] or '')[:22]:<22}  "
            f"{(row['location'] or '')[:18]}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="job-fetcher SQLite state store")
    ap.add_argument("--db", default=DEFAULT_DB_PATH, help="database path")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the database and tables")
    p_list = sub.add_parser("list", help="list jobs")
    p_list.add_argument("status", nargs="?", choices=STATUSES, help="filter by status")
    p_show = sub.add_parser("show", help="dump one job as JSON")
    p_show.add_argument("job_id", type=int)
    p_set = sub.add_parser("set-status", help="transition a job")
    p_set.add_argument("job_id", type=int)
    p_set.add_argument("status", choices=STATUSES)
    p_set.add_argument("--force", action="store_true")
    p_set.add_argument("--note")
    sub.add_parser("stats", help="counts per status")

    args = ap.parse_args(argv)
    conn = connect(args.db)

    if args.cmd == "init":
        init_db(conn)
        print(f"initialized {args.db}")
    elif args.cmd == "list":
        init_db(conn)
        rows = jobs_by_status(conn, args.status)
        if not rows:
            print("(no jobs)")
        for r in rows:
            print(_fmt(r))
    elif args.cmd == "show":
        init_db(conn)
        row = get_job(conn, args.job_id)
        if not row:
            print(f"no job {args.job_id}", file=sys.stderr)
            return 1
        print(json.dumps({k: row[k] for k in row.keys()}, indent=2, ensure_ascii=False))
    elif args.cmd == "set-status":
        init_db(conn)
        try:
            set_status(conn, args.job_id, args.status, note=args.note, force=args.force)
            print(f"job {args.job_id} -> {args.status}")
        except TransitionError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    elif args.cmd == "stats":
        init_db(conn)
        counts = status_counts(conn)
        total = sum(counts.values())
        for s in STATUSES:
            print(f"  {s:<9} {counts.get(s, 0)}")
        print(f"  {'TOTAL':<9} {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
