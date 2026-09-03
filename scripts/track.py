#!/usr/bin/env python3
"""Record application outcomes for the job-fetcher loop.

A thin, friendly wrapper over db.py's status machine for the TRACK step. Each
subcommand moves one job to a terminal-ish status and optionally attaches a note;
`note` attaches a note without changing status; `board` prints the live pipeline.

Transitions (validated by db.py; use --force to override):
    applied   TAILORED -> APPLIED
    response  APPLIED  -> RESPONSE   (employer replied / interview)
    rejected  APPLIED  -> REJECTED
    ghosted   APPLIED  -> GHOSTED    (no reply)
    offer     RESPONSE -> OFFER      (selected - you got the job)

Standalone CLI (for testing):
    python track.py applied 10 --note "applied via company portal"
    python track.py response 10 --note "recruiter call booked"
    python track.py rejected 10
    python track.py ghosted 10
    python track.py offer 10 --note "contract signed"
    python track.py note 10 "followed up by email"
    python track.py board
"""
from __future__ import annotations

import argparse
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import db  # noqa: E402

# subcommand -> target status
OUTCOMES = {
    "applied": db.APPLIED,
    "response": db.RESPONSE,
    "rejected": db.REJECTED,
    "ghosted": db.GHOSTED,
    "offer": db.OFFER,
}

# what shows up as the "application pipeline" in `board`
PIPELINE = [db.APPROVED, db.TAILORED, db.APPLIED, db.RESPONSE, db.OFFER,
            db.REJECTED, db.GHOSTED]


def _row_line(r) -> str:
    score = "--" if r["score"] is None else str(r["score"])
    return (f"  [{r['id']:>3}] {r['status']:<8} score={score:>3}  "
            f"{(r['title'] or '')[:42]:<42}  {(r['company'] or '')[:22]}")


def cmd_outcome(conn, job_id: int, status: str, note: str | None, force: bool) -> int:
    try:
        db.set_status(conn, job_id, status, note=note, force=force)
    except db.TransitionError as e:
        print(f"error: {e}\n(hint: pass --force to override)", file=sys.stderr)
        return 1
    if note:
        db.add_note(conn, job_id, note)
    print(f"job {job_id} -> {status}" + (f"  ({note})" if note else ""))
    return 0


def cmd_note(conn, job_id: int, text: str) -> int:
    if db.get_job(conn, job_id) is None:
        print(f"no job {job_id}", file=sys.stderr)
        return 1
    db.add_note(conn, job_id, text)
    print(f"note added to job {job_id}")
    return 0


def cmd_board(conn) -> int:
    counts = db.status_counts(conn)
    print("Application pipeline:")
    for st in PIPELINE:
        rows = db.jobs_by_status(conn, st)
        if not rows:
            continue
        print(f"\n{st} ({counts.get(st, 0)}):")
        for r in rows:
            print(_row_line(r))
    if not any(counts.get(st) for st in PIPELINE):
        print("  (nothing in the pipeline yet — approve some ranked jobs first)")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="record application outcomes")
    ap.add_argument("--db", default=db.DEFAULT_DB_PATH)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in OUTCOMES:
        p = sub.add_parser(name, help=f"mark job as {OUTCOMES[name]}")
        p.add_argument("job_id", type=int)
        p.add_argument("--note")
        p.add_argument("--force", action="store_true")
    p_note = sub.add_parser("note", help="attach a note without changing status")
    p_note.add_argument("job_id", type=int)
    p_note.add_argument("text")
    sub.add_parser("board", help="show the application pipeline")

    args = ap.parse_args(argv)
    conn = db.connect(args.db)
    db.init_db(conn)

    if args.cmd in OUTCOMES:
        return cmd_outcome(conn, args.job_id, OUTCOMES[args.cmd], args.note, args.force)
    if args.cmd == "note":
        return cmd_note(conn, args.job_id, args.text)
    if args.cmd == "board":
        return cmd_board(conn)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
