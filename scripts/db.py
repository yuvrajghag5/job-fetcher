#!/usr/bin/env python3
r"""SQLite state store for the job-fetcher skill.

Holds every fetched job and its position in the application lifecycle. All other
scripts (fetch.py, track.py) import from here so the schema lives in one place.

Status lifecycle (see VALID_TRANSITIONS):

    NEW -> RANKED -> APPROVED -> TAILORED -> APPLIED -> RESPONSE -> OFFER
       \       \-> SKIPPED                           \-> REJECTED
        \-> SKIPPED_LOW_MATCH -> APPROVED             \-> GHOSTED
    (NEW / RANKED / APPROVED / TAILORED) -> EXPIRED   # posting aged out / closed

  NEW               just fetched, not yet scored by Claude
  RANKED            Claude scored it (score + reasons stored)
  APPROVED          user approved it from the shortlist -> queue for tailoring
  SKIPPED           user rejected it at review (off-ramp, terminal)
  SKIPPED_LOW_MATCH auto-gated: deterministic match_score below min_match_score;
                    parked with its Match Report (user may override -> APPROVED)
  TAILORED  cv.md + cover_letter.md written for it
  APPLIED   user applied manually
  RESPONSE  employer replied / interview
  OFFER     selected — the job was won (terminal)
  REJECTED  employer rejected after applying (terminal)
  GHOSTED   no reply after applying (terminal)
  EXPIRED   aged past the freshness cutoff before being applied to (terminal)

Standalone CLI (for testing):
    python db.py init                    # create the database
    python db.py list [STATUS]           # list jobs, optionally by status
    python db.py show <job_id>           # dump one job
    python db.py set-status <id> STATUS  # force a transition (validated)
    python db.py expire [--days N]       # retire stale pre-apply jobs -> EXPIRED
    python db.py stats                   # counts per status
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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
SKIPPED_LOW_MATCH = "SKIPPED_LOW_MATCH"
TAILORED = "TAILORED"
APPLIED = "APPLIED"
RESPONSE = "RESPONSE"
OFFER = "OFFER"
REJECTED = "REJECTED"
GHOSTED = "GHOSTED"
EXPIRED = "EXPIRED"

STATUSES = [NEW, RANKED, APPROVED, SKIPPED, SKIPPED_LOW_MATCH, TAILORED, APPLIED,
            RESPONSE, OFFER, REJECTED, GHOSTED, EXPIRED]

# Statuses a job can still expire from (it hasn't been applied to yet).
EXPIRABLE = [NEW, RANKED, APPROVED, TAILORED]

VALID_TRANSITIONS = {
    NEW: [RANKED, EXPIRED, SKIPPED_LOW_MATCH],
    RANKED: [APPROVED, SKIPPED, EXPIRED, SKIPPED_LOW_MATCH],
    APPROVED: [TAILORED, SKIPPED, EXPIRED],
    SKIPPED: [],
    # low-match is an auto-gate, not a dead end: the user can still override it
    # up to APPROVED after reading the Match Report, or let it expire.
    SKIPPED_LOW_MATCH: [APPROVED, EXPIRED],
    TAILORED: [APPLIED, SKIPPED, EXPIRED],
    APPLIED: [RESPONSE, REJECTED, GHOSTED],
    RESPONSE: [OFFER, REJECTED, GHOSTED],
    OFFER: [],
    REJECTED: [],
    GHOSTED: [],
    EXPIRED: [],
}


class TransitionError(ValueError):
    """Raised when an illegal status transition is attempted."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def age_days(iso: str | None) -> int | None:
    """Whole days between an ISO timestamp (or YYYY-MM-DD) and now (UTC)."""
    if not iso:
        return None
    stamp = iso[:19] if "T" in iso else iso[:10]
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(stamp, fmt).replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - dt).days
        except ValueError:
            continue
    return None


# --- source-independent fingerprint (cross-source dedup) -------------------
# The UNIQUE `hash` catches exact repeats within a source; the `fingerprint`
# catches the SAME posting arriving from different boards (Bundesagentur vs
# LinkedIn vs Arbeitnow), which have different `source`, company suffixes and
# location strings. We normalize those away and key on company + title + city.

# gender/diversity markers: (m/w/d), w/m/d, m/f/x, (m/w/d/i) ...
_GENDER_RE = re.compile(r"\(?\s*[mwfdxin](\s*/\s*[mwfdxin])+\s*\)?", re.IGNORECASE)
# common German/English legal-entity suffixes and filler on company names
_LEGAL_RE = re.compile(
    r"\b(gmbh|mbh|ag|se|kgaa|kg|ohg|ug|e\.?\s?v|co|inc|ltd|llc|plc|group|"
    r"holding|deutschland|germany|international)\b",
    re.IGNORECASE,
)


def _norm(s: str | None) -> str:
    s = (s or "").lower()
    s = _GENDER_RE.sub(" ", s)
    s = re.sub(r"[^a-z0-9äöüß]+", " ", s)          # drop punctuation
    return re.sub(r"\s+", " ", s).strip()


def job_fingerprint(company: str | None, title: str | None,
                    location: str | None) -> str:
    """A source-independent dedup key. Empty string when too little to match on."""
    comp = _norm(_LEGAL_RE.sub(" ", company or ""))
    ttl = _norm(title)
    city = _norm((location or "").split(",")[0])   # first token = city
    if not ttl or (not comp and not city):
        return ""                                   # not enough signal — don't dedup
    return hashlib.sha256(f"{comp}|{ttl}|{city}".encode("utf-8")).hexdigest()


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
            fingerprint   TEXT,                   -- source-independent dedup key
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
            score         INTEGER,                -- Claude's qualitative fit score 0-100 (RANKED)
            score_reasons TEXT,                   -- Claude's 2-4 reasons
            match_score   INTEGER,                -- deterministic JD-overlap score 0-100 (gates)
            match_report  TEXT,                   -- human-readable Match Report (markdown)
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
    _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Additive migrations for databases created before a column existed."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    if "fingerprint" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN fingerprint TEXT")
        conn.commit()
    # deterministic match scoring + report (added with the accuracy overhaul)
    if "match_score" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN match_score INTEGER")
        conn.commit()
    if "match_report" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN match_report TEXT")
        conn.commit()
    # index is created here (not in the CREATE script) so it can't run before the
    # column exists on a database migrated up from an older schema.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_fingerprint ON jobs(fingerprint)")
    conn.commit()
    # backfill any rows still missing a fingerprint (new column, or old inserts)
    rows = conn.execute(
        "SELECT id, company, title, location FROM jobs WHERE fingerprint IS NULL"
    ).fetchall()
    if rows:
        for r in rows:
            conn.execute(
                "UPDATE jobs SET fingerprint = ? WHERE id = ?",
                (job_fingerprint(r["company"], r["title"], r["location"]), r["id"]),
            )
        conn.commit()


# --- writes ----------------------------------------------------------------

def insert_job(conn: sqlite3.Connection, job: dict) -> tuple[int | None, bool]:
    """Insert a normalized job dict. Returns (job_id, inserted?).

    Dedup happens at two levels: a source-independent `fingerprint` catches the
    same posting arriving from different boards, and the UNIQUE `hash` catches
    exact repeats. Either match is a no-op returning (existing_id, False).
    Expected keys: hash, source, title (required); external_id, company,
    location, url, description, posted_date, query_role, raw_json (optional).
    """
    ts = now_iso()
    fp = job.get("fingerprint") or job_fingerprint(
        job.get("company"), job.get("title"), job.get("location"))

    # cross-source dedup: same posting from another board is already stored
    if fp:
        row = conn.execute(
            "SELECT id FROM jobs WHERE fingerprint = ? LIMIT 1", (fp,)).fetchone()
        if row:
            return row["id"], False

    try:
        cur = conn.execute(
            """
            INSERT INTO jobs (hash, fingerprint, source, external_id, title, company,
                              location, url, description, posted_date, query_role,
                              raw_json, status, fetched_at, updated_at)
            VALUES (:hash, :fingerprint, :source, :external_id, :title, :company,
                    :location, :url, :description, :posted_date, :query_role,
                    :raw_json, 'NEW', :ts, :ts)
            """,
            {
                "hash": job["hash"],
                "fingerprint": fp or None,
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
    # Option A: keep state/dashboard.html current on every meaningful write. Only the
    # statuses the dashboard renders (or that remove a rendered row) trigger a rebuild,
    # so RANKED/APPROVED churn during ranking loops stays cheap.
    if to_status in DASHBOARD_REFRESH_ON:
        refresh_dashboard()


# Statuses whose transition changes what the dashboard shows (TAILORED + sent), or
# removes an already-shown row (EXPIRED/SKIPPED from TAILORED). RANKED/APPROVED/NEW
# are not rendered, so they never trigger a rebuild.
DASHBOARD_REFRESH_ON = {TAILORED, APPLIED, RESPONSE, OFFER, REJECTED, GHOSTED,
                        EXPIRED, SKIPPED}


def refresh_dashboard(db_path: str = DEFAULT_DB_PATH) -> None:
    """Regenerate state/dashboard.html from the tracker. Best-effort: a dashboard
    failure must never break a tracker write. Set JOBFETCHER_NO_DASHBOARD=1 to skip
    (e.g. bulk imports)."""
    if os.environ.get("JOBFETCHER_NO_DASHBOARD"):
        return
    try:
        import dashboard  # lazy import avoids a circular import at module load
        stats = dashboard.generate(db_path=db_path, quiet=True)
        print(f"  ↳ dashboard.html refreshed "
              f"({stats['sent']} sent, {stats['tailored']} tailored)", file=sys.stderr)
    except Exception as e:  # noqa: BLE001 - never let this break the write
        print(f"  (dashboard auto-refresh skipped: {e})", file=sys.stderr)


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


def set_match(conn: sqlite3.Connection, job_id: int, match_score: int,
              report: str) -> None:
    """Store the deterministic match score + Match Report. Does NOT change status;
    the caller decides whether to gate (SKIPPED_LOW_MATCH) or advance."""
    conn.execute(
        "UPDATE jobs SET match_score = ?, match_report = ?, updated_at = ? WHERE id = ?",
        (match_score, report, now_iso(), job_id),
    )
    conn.commit()


def count_transitions_today(conn: sqlite3.Connection, to_status: str) -> int:
    """How many jobs entered `to_status` today (UTC) -- powers the daily cap."""
    today = datetime.now(timezone.utc).date().isoformat()
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM status_history "
        "WHERE to_status = ? AND substr(changed_at, 1, 10) = ?",
        (to_status, today),
    ).fetchone()
    return row["n"] if row else 0


def expire_stale(conn: sqlite3.Connection, days: int) -> list[int]:
    """Retire not-yet-applied jobs older than `days` (by fetched_at) -> EXPIRED.

    Only touches EXPIRABLE statuses (NEW/RANKED/APPROVED/TAILORED); applied jobs
    and terminal ones are left alone. Returns the ids expired.
    """
    placeholders = ",".join("?" for _ in EXPIRABLE)
    rows = conn.execute(
        f"SELECT id, fetched_at FROM jobs WHERE status IN ({placeholders})",
        EXPIRABLE,
    ).fetchall()
    expired: list[int] = []
    for r in rows:
        a = age_days(r["fetched_at"])
        if a is not None and a >= days:
            set_status(conn, r["id"], EXPIRED, note=f"auto-expired ({a}d old)")
            expired.append(r["id"])
    return expired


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
    p_exp = sub.add_parser("expire", help="retire stale pre-apply jobs -> EXPIRED")
    p_exp.add_argument("--days", type=int, default=30,
                       help="expire not-yet-applied jobs fetched >= N days ago (default 30)")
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
    elif args.cmd == "expire":
        init_db(conn)
        ids = expire_stale(conn, args.days)
        if ids:
            print(f"expired {len(ids)} stale job(s) (>= {args.days}d): "
                  + ", ".join(str(i) for i in ids))
        else:
            print(f"nothing to expire (no pre-apply jobs >= {args.days}d old)")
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
