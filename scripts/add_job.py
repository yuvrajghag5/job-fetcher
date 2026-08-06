#!/usr/bin/env python3
"""Add a job MANUALLY from a pasted job description.

Why this exists: LinkedIn, StepStone, Indeed and Xing carry many of the best
roles, but they cannot be fetched automatically - their terms forbid scraping,
they gate content behind logins, and they render listings client-side. Rather
than fight that, the user pastes the job description and the job enters the SAME
pipeline as an auto-fetched one: RANK -> REVIEW -> TAILOR -> APPLY -> TRACK.

The job is stored with source `manual-<portal>` so insights.py can report how the
manual portals perform against the auto-fetched sources.

    # description from a file
    python scripts/add_job.py --company "SAP" --title "Working Student AI Quality" \
        --location Walldorf --portal linkedin \
        --url "https://www.linkedin.com/jobs/view/4422053681" --description-file jd.txt

    # description piped on stdin
    cat jd.txt | python scripts/add_job.py --company "Acme" --title "Werkstudent Data Science" \
        --portal stepstone

Prints the new job id; rank it next with db.set_score(), then tailor as usual.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from datetime import date

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import db  # noqa: E402

PORTALS = ["linkedin", "stepstone", "indeed", "xing", "company", "other"]


def add_job(*, company: str, title: str, description: str, location: str = "",
            url: str | None = None, portal: str = "other",
            posted_date: str | None = None, db_path: str = db.DEFAULT_DB_PATH):
    """Insert a manually-pasted job as NEW. Returns (job_id, was_new)."""
    source = f"manual-{portal}"
    # hash keeps manual entries distinct per company+title+location+source;
    # db.insert_job also computes a source-independent fingerprint, so a job we
    # already auto-fetched will be recognised as a duplicate rather than re-added.
    raw = "|".join((source, company, title, location)).lower()
    job = {
        "hash": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "source": source,
        "external_id": None,
        "title": title,
        "company": company,
        "location": location,
        "url": url,
        "description": description,
        "posted_date": posted_date or date.today().isoformat(),
        "query_role": None,
        "raw_json": None,
    }
    conn = db.connect(db_path)
    db.init_db(conn)
    return db.insert_job(conn, job)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="add a job from a pasted job description")
    ap.add_argument("--company", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--location", default="")
    ap.add_argument("--url", help="the posting/apply URL (so you can find it again)")
    ap.add_argument("--portal", choices=PORTALS, default="other",
                    help="where the posting came from (stored as source=manual-<portal>)")
    ap.add_argument("--posted-date", help="YYYY-MM-DD (defaults to today)")
    ap.add_argument("--description-file", help="file with the JD text; omit to read stdin")
    ap.add_argument("--db", default=db.DEFAULT_DB_PATH)
    args = ap.parse_args(argv)

    if args.description_file:
        with open(args.description_file, encoding="utf-8") as fh:
            desc = fh.read()
    else:
        desc = sys.stdin.read()
    desc = desc.strip()
    if len(desc) < 50:
        print("error: description is empty or too short - paste the real JD text",
              file=sys.stderr)
        return 1

    job_id, was_new = add_job(
        company=args.company, title=args.title, description=desc,
        location=args.location, url=args.url, portal=args.portal,
        posted_date=args.posted_date, db_path=args.db,
    )
    if was_new:
        print(f"added job {job_id}  [{args.company} - {args.title}]  "
              f"source=manual-{args.portal}  status=NEW")
        print(f"next: rank it (db.set_score), then tailor into applications/{job_id}/")
    else:
        print(f"duplicate - this job is already tracked as id {job_id} "
              f"(matched on company+title+location)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
