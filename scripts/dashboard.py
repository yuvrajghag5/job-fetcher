#!/usr/bin/env python3
"""Generate the applications dashboard from the tracker.

Reads state/jobs.db, builds one record per sent/tailored job, and injects the JSON
into references/dashboard_template.html (replacing __DATA__, __TODAY__ and __NAME__).
Writes a
self-contained HTML file (default state/dashboard.html) that is published as an
Artifact. Never hand-edit the output - rerun this instead.

Each `external-*` source is the user's IMPORTED application history (pre-tool); those
rows are tagged kind="history" so the template can keep them visually separate from
kind="pipeline" (fetched + pasted). Blending the two is what once produced wrong
analysis - the tag prevents it.

    python scripts/dashboard.py                 # -> state/dashboard.html
    python scripts/dashboard.py --out foo.html  # custom output path
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, timezone, datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import db  # noqa: E402

SKILL_ROOT = os.path.dirname(SCRIPT_DIR)
TEMPLATE = os.path.join(SKILL_ROOT, "references", "dashboard_template.html")
DEFAULT_OUT = os.path.join(SKILL_ROOT, "state", "dashboard.html")

SENT = ("APPLIED", "REJECTED", "RESPONSE", "OFFER", "GHOSTED")

PROFILE = os.path.join(SKILL_ROOT, "assets", "profile", "profile.yaml")


def _display_name() -> str:
    """Header name for the dashboard, read from the local (git-ignored) profile.
    Falls back to a generic label so the shipped template carries no personal data."""
    try:
        with open(PROFILE, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("name:"):
                    n = line.split(":", 1)[1].strip().strip('"\'')
                    if n:
                        return n
    except OSError:
        pass
    return "Job Applications"


def _applied_on(conn, r) -> str:
    """When the application was actually sent. For imported history that is the real
    historical date stored in posted_date; for pipeline rows it is the APPLIED
    transition timestamp."""
    if (r["source"] or "").startswith("external"):
        return (r["posted_date"] or "")[:10]
    row = conn.execute(
        "SELECT changed_at FROM status_history WHERE job_id=? AND to_status='APPLIED' "
        "ORDER BY id LIMIT 1", (r["id"],)).fetchone()
    if row:
        return (row["changed_at"] or "")[:10]
    return (r["updated_at"] or r["posted_date"] or "")[:10]


def build_records(conn) -> list[dict]:
    recs = []
    for r in conn.execute(
        "SELECT * FROM jobs WHERE status IN "
        "('APPLIED','REJECTED','RESPONSE','OFFER','GHOSTED','TAILORED')"
    ).fetchall():
        sent = r["status"] in SENT
        recs.append({
            "company": r["company"] or "?",
            "role": r["title"] or "?",
            "status": r["status"],
            "location": r["location"] or "",
            "date": _applied_on(conn, r) if sent else "",
            "sent": sent,
            "kind": "history" if (r["source"] or "").startswith("external") else "pipeline",
        })
    recs.sort(key=lambda x: x["date"], reverse=True)
    return recs


def generate(db_path: str | None = None, out: str | None = None,
             today: str | None = None, quiet: bool = False) -> dict:
    """Build state/dashboard.html from the tracker. Returns a small stats dict.

    Importable so db.set_status can auto-refresh the dashboard on every write
    (Option A). `quiet` suppresses the human-readable summary; the CLI leaves it on.
    """
    db_path = db_path or db.DEFAULT_DB_PATH
    out = out or DEFAULT_OUT
    today = today or date.today().isoformat()

    conn = db.connect(db_path)
    db.init_db(conn)
    recs = build_records(conn)

    with open(TEMPLATE, encoding="utf-8") as fh:
        html = fh.read()
    html = html.replace("__DATA__", json.dumps(recs, ensure_ascii=False))
    html = html.replace("__TODAY__", today)
    html = html.replace("__NAME__", _display_name())

    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)

    sent = [r for r in recs if r["sent"]]
    pipe = sum(1 for r in sent if r["kind"] == "pipeline")
    stats = {"out": out, "bytes": os.path.getsize(out), "sent": len(sent),
             "pipeline": pipe, "history": len(sent) - pipe,
             "tailored": len(recs) - len(sent)}
    if not quiet:
        print(f"wrote {out} ({stats['bytes']} bytes)")
        print(f"  {stats['sent']} sent ({pipe} pipeline, {stats['history']} imported "
              f"history), {stats['tailored']} tailored-not-sent")
        print("  publish it as an Artifact; rerun this script to refresh.")
    return stats


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="generate the applications dashboard")
    ap.add_argument("--db", default=db.DEFAULT_DB_PATH)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--today", default=date.today().isoformat(),
                    help="ISO date used for the 'today'/'this week' counters")
    args = ap.parse_args(argv)
    generate(db_path=args.db, out=args.out, today=args.today)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
