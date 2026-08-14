#!/usr/bin/env python3
"""Pipeline insights for the job-fetcher loop — the missing observability layer.

The status machine already records everything; this reads it back and answers the
questions the raw `db.py stats` count can't: Is the loop *stalled*? Which good
jobs are sitting un-actioned? Are ranked jobs going stale? How is each source
pulling its weight? Dependency-free (stdlib + the existing SQLite store).

    python scripts/insights.py                 # full report
    python scripts/insights.py --stale-days 21 # flag RANKED jobs older than N days
    python scripts/insights.py --min-score 60  # "worth actioning" threshold
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import db  # noqa: E402

# The pipeline, in the order a job flows through it.
FUNNEL = [db.NEW, db.RANKED, db.APPROVED, db.TAILORED, db.APPLIED]
TERMINAL = [db.RESPONSE, db.REJECTED, db.GHOSTED, db.SKIPPED,
            db.SKIPPED_LOW_MATCH, db.EXPIRED]


def _band(score) -> str:
    if score is None:
        return "unscored"
    return "80-100" if score >= 80 else "60-79" if score >= 60 else \
           "40-59" if score >= 40 else "0-39"


def _bar(n: int, total: int, width: int = 28) -> str:
    if total <= 0:
        return ""
    filled = round(width * n / total)
    return "#" * filled + "." * (width - filled)


def _age_days(iso: str | None) -> int | None:
    if not iso:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(iso[:19] if "T" in iso else iso, fmt.replace("%z", ""))
            dt = dt.replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - dt).days
        except ValueError:
            continue
    return None


def report(conn: sqlite3.Connection, *, min_score: int, stale_days: int) -> None:
    counts = db.status_counts(conn)
    total = sum(counts.values())
    print(f"\n=== job-fetcher pipeline insights  ({total} jobs total) ===")

    # --- funnel ---
    print("\nFunnel (where every job currently sits):")
    for st in FUNNEL:
        n = counts.get(st, 0)
        print(f"  {st:<9} {n:>4}  {_bar(n, total)}")
    term = {st: counts.get(st, 0) for st in TERMINAL if counts.get(st, 0)}
    if term:
        print("  " + "  ".join(f"{k}={v}" for k, v in term.items()))

    # --- stall detector: the whole point of the tool is to *move* jobs ---
    ranked = counts.get(db.RANKED, 0)
    approved_or_beyond = sum(counts.get(s, 0) for s in
                             (db.APPROVED, db.TAILORED, db.APPLIED,
                              db.RESPONSE, db.REJECTED, db.GHOSTED))
    good_idle = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE status = ? AND score >= ?",
        (db.RANKED, min_score),
    ).fetchone()[0]
    if good_idle and approved_or_beyond == 0:
        print(f"\n  ** STALL: {good_idle} job(s) scoring >= {min_score} are RANKED but never "
              f"approved. The loop stopped at the review gate. **")
    elif good_idle:
        print(f"\n  {good_idle} job(s) scoring >= {min_score} are still awaiting review.")

    # --- score distribution among ranked+ ---
    print(f"\nScore distribution (all scored jobs):")
    bands = [("80-100", 80, 101), ("60-79", 60, 80), ("40-59", 40, 60), ("0-39", 0, 40)]
    scored_total = conn.execute("SELECT COUNT(*) FROM jobs WHERE score IS NOT NULL").fetchone()[0]
    for label, lo, hi in bands:
        n = conn.execute("SELECT COUNT(*) FROM jobs WHERE score >= ? AND score < ?",
                         (lo, hi)).fetchone()[0]
        print(f"  {label:<7} {n:>4}  {_bar(n, scored_total)}")

    # --- the actionable list: good jobs waiting on the user ---
    rows = conn.execute(
        "SELECT id, score, title, company FROM jobs "
        "WHERE status = ? AND score >= ? ORDER BY score DESC",
        (db.RANKED, min_score),
    ).fetchall()
    if rows:
        print(f"\nWorth actioning now (RANKED, score >= {min_score}):")
        for r in rows:
            title = (r["title"] or "")[:44]
            print(f"  [{r['id']:>3}] {r['score']:>3}  {title:<44}  {(r['company'] or '')[:22]}")

    # --- staleness: a 30-day-old posting may already be closed ---
    stale = conn.execute(
        "SELECT id, score, title, fetched_at FROM jobs WHERE status = ? ORDER BY fetched_at",
        (db.RANKED,),
    ).fetchall()
    aged = [(r, _age_days(r["fetched_at"])) for r in stale]
    aged = [(r, a) for r, a in aged if a is not None and a >= stale_days]
    if aged:
        print(f"\nGoing stale (RANKED, fetched >= {stale_days}d ago — may be closed):")
        for r, a in aged[:10]:
            print(f"  [{r['id']:>3}] {a:>3}d old  {(r['title'] or '')[:44]}")
        if len(aged) > 10:
            print(f"  ... and {len(aged) - 10} more")

    # --- source ROI ---
    # IMPORTANT: `external-*` sources are NOT fetch sources. They are a one-time
    # import of the user's OWN application history (Google Sheet + Gmail, made before
    # this tool existed). Nothing fetches from them; they are unscored by design and
    # skew old. Keep them visually separate so their numbers are never mistaken for a
    # badly-converting fetch source. `manual-*` = pasted JDs (the primary channel).
    print("\nPipeline sources (fetched / pasted):")
    for r in conn.execute("SELECT source, COUNT(*) n FROM jobs "
                          "WHERE source NOT LIKE 'external%' GROUP BY source ORDER BY n DESC"):
        print(f"  {r['source']:<16} {r['n']:>4}  {_bar(r['n'], total)}")
    hist = conn.execute("SELECT COUNT(*) FROM jobs WHERE source LIKE 'external%'").fetchone()[0]
    if hist:
        print(f"  (+ {hist} imported history rows [external-*]: the user's prior "
              f"applications, not fetched - excluded from source ROI)")

    # --- outcome rate: pipeline applications ONLY ---
    # Restrict to what the pipeline actually produced. Imported-history outcomes are
    # months old and would drag the rate down misleadingly, so they are reported
    # separately, not blended in.
    applied_rows = conn.execute(
        "SELECT score, source, status FROM jobs "
        "WHERE status IN (?,?,?,?) AND source NOT LIKE 'external%'",
        (db.APPLIED, db.RESPONSE, db.REJECTED, db.GHOSTED),
    ).fetchall()
    if applied_rows:
        n = len(applied_rows)
        resp = sum(1 for r in applied_rows if r["status"] == db.RESPONSE)
        print(f"\nOutcomes (pipeline applications only): {n} applied  ->  {resp} response(s) "
              f"({100 * resp / n:.0f}% response rate)")

        def _breakdown(key_fn, label):
            groups: dict[str, list] = {}
            for r in applied_rows:
                groups.setdefault(key_fn(r), []).append(r)
            if len(groups) > 1:  # only worth showing once there's variety
                print(f"  response rate by {label}:")
                for k in sorted(groups):
                    rows = groups[k]
                    got = sum(1 for r in rows if r["status"] == db.RESPONSE)
                    print(f"    {k:<12} {got}/{len(rows)}  ({100 * got / len(rows):.0f}%)")

        _breakdown(lambda r: _band(r["score"]), "score band")
        _breakdown(lambda r: r["source"], "source")

    hist_apps = conn.execute(
        "SELECT status, COUNT(*) n FROM jobs "
        "WHERE status IN (?,?,?,?) AND source LIKE 'external%' GROUP BY status",
        (db.APPLIED, db.RESPONSE, db.REJECTED, db.GHOSTED),
    ).fetchall()
    if hist_apps:
        d = {r["status"]: r["n"] for r in hist_apps}
        tot = sum(d.values())
        print(f"\nImported history (pre-tool, informational only): {tot} applications "
              f"- {d.get(db.REJECTED,0)} rejected, {d.get(db.APPLIED,0)} no reply. "
              f"Old; do NOT compare its rate against pipeline sources.")
    print()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="job-fetcher pipeline insights")
    ap.add_argument("--db", default=db.DEFAULT_DB_PATH)
    ap.add_argument("--min-score", type=int, default=60,
                    help="threshold for a job being 'worth actioning' (default 60)")
    ap.add_argument("--stale-days", type=int, default=21,
                    help="flag RANKED jobs fetched at least this many days ago")
    args = ap.parse_args(argv)
    conn = db.connect(args.db)
    db.init_db(conn)
    report(conn, min_score=args.min_score, stale_days=args.stale_days)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
