#!/usr/bin/env python3
"""Fetch jobs into the SQLite store.

Reads target_roles / target_locations from assets/profile/profile.yaml, queries
each source, normalizes results, dedups on a hash of source+company+title+
location, and inserts NEW rows via db.py. Newly inserted jobs are optionally
enriched with their full description from the detail endpoint.

Currently one source is implemented — the Bundesagentur fuer Arbeit "Jobsuche"
API (free, official, strong German + Werkstudent coverage). More sources can be
added by writing another `fetch_<source>()` generator and registering it in
SOURCES; the pipeline (dedup, description enrichment, insert) stays unchanged.

Verified API facts (July 2026):
  search  GET https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobs
          header  X-API-Key: jobboerse-jobsuche
          params  was, wo, umkreis, size, page, veroeffentlichtseit, arbeitszeit
          results in `stellenangebote[]`; each has titel, arbeitgeber,
          arbeitsort{ort,plz,region}, refnr, aktuelleVeroeffentlichungsdatum,
          optional externeUrl
  detail  GET .../pc/v4/jobdetails/{base64(refnr)} -> stellenangebotsBeschreibung

Standalone CLI (for testing):
    python fetch.py                         # full run from profile.yaml
    python fetch.py --role "Werkstudent Data Science" --location Mannheim
    python fetch.py --dry-run               # fetch+normalize, print, don't insert
    python fetch.py --no-details            # skip per-job description enrichment
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import time
from typing import Iterable, Iterator

import requests
import yaml

# make db.py importable no matter the CWD
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import db  # noqa: E402

SKILL_ROOT = os.path.dirname(SCRIPT_DIR)
PROFILE_PATH = os.path.join(SKILL_ROOT, "assets", "profile", "profile.yaml")
# THE single place to edit what gets fetched (roles, locations, tuning).
SEARCH_CONFIG_PATH = os.path.join(SKILL_ROOT, "search_config.yaml")

BA_BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
BA_SEARCH = BA_BASE + "/pc/v4/jobs"
BA_DETAIL = BA_BASE + "/pc/v4/jobdetails/{refnr_b64}"
BA_PORTAL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"
# The Bundesagentur "Jobsuche" key is a PUBLIC, fixed value (same for everyone) —
# not a personal secret. Overridable via env var if you ever need to.
BA_API_KEY = os.environ.get("JOBSUCHE_API_KEY", "jobboerse-jobsuche")
BA_HEADERS = {"X-API-Key": BA_API_KEY, "Accept": "application/json"}

# locations that mean "no fixed place, work from home" -> query via arbeitszeit=ho
REMOTE_ALIASES = {"remote", "homeoffice", "home office", "home-office", "telearbeit"}


# --- helpers ---------------------------------------------------------------

def load_profile(path: str = PROFILE_PATH) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_search_config(path: str = SEARCH_CONFIG_PATH) -> dict:
    """Load roles / locations / fetch-tuning from search_config.yaml (if present)."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def job_hash(source: str, company: str, title: str, location: str) -> str:
    raw = "|".join((source, company or "", title or "", location or "")).lower()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# --- source: Bundesagentur fuer Arbeit -------------------------------------

def fetch_bundesagentur(role: str, location: str, *, umkreis: int, size: int,
                        max_pages: int, veroeffentlicht_seit: int,
                        session: requests.Session, sleep: float) -> Iterator[dict]:
    """Yield normalized job dicts (without hash/description) for one role x location."""
    params = {
        "was": role,
        "size": size,
        "veroeffentlichtseit": veroeffentlicht_seit,
        "angebotsart": 1,  # 1 = employment (incl. Werkstudent/part-time)
    }
    if location and location.strip().lower() in REMOTE_ALIASES:
        params["arbeitszeit"] = "ho"  # home/telework; no `wo`
    elif location:
        params["wo"] = location
        params["umkreis"] = umkreis

    for page in range(1, max_pages + 1):
        params["page"] = page
        try:
            resp = session.get(BA_SEARCH, params=params, headers=BA_HEADERS, timeout=30)
        except requests.RequestException as e:
            print(f"    ! request failed ({role} / {location} p{page}): {e}", file=sys.stderr)
            return
        if resp.status_code != 200:
            print(f"    ! HTTP {resp.status_code} ({role} / {location} p{page})", file=sys.stderr)
            return
        data = resp.json()
        items = data.get("stellenangebote") or []
        if not items:
            return
        for it in items:
            yield normalize_bundesagentur(it, query_role=role)
        # stop early if we've passed the last page of results
        if page * size >= (data.get("maxErgebnisse") or 0):
            return
        if sleep:
            time.sleep(sleep)


def normalize_bundesagentur(it: dict, *, query_role: str) -> dict:
    ort = (it.get("arbeitsort") or {})
    place = ort.get("ort") or ort.get("plz") or ""
    region = ort.get("region")
    location = ", ".join(p for p in (place, region) if p) if region else place
    refnr = it.get("refnr") or ""
    url = it.get("externeUrl") or (BA_PORTAL.format(refnr=refnr) if refnr else None)
    return {
        "source": "bundesagentur",
        "external_id": refnr,
        "title": it.get("titel") or it.get("beruf") or "(untitled)",
        "company": it.get("arbeitgeber"),
        "location": location,
        "url": url,
        "posted_date": it.get("aktuelleVeroeffentlichungsdatum"),
        "query_role": query_role,
        "raw_json": json.dumps(it, ensure_ascii=False),
    }


def fetch_bundesagentur_description(refnr: str, session: requests.Session) -> str | None:
    if not refnr:
        return None
    b64 = base64.b64encode(refnr.encode("utf-8")).decode("ascii")
    try:
        resp = session.get(BA_DETAIL.format(refnr_b64=b64), headers=BA_HEADERS, timeout=30)
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    desc = resp.json().get("stellenangebotsBeschreibung")
    return desc.strip() if isinstance(desc, str) else None


# registry — add more sources here later
SOURCES = {
    "bundesagentur": fetch_bundesagentur,
}
DESCRIPTION_FETCHERS = {
    "bundesagentur": fetch_bundesagentur_description,
}


# --- pipeline --------------------------------------------------------------

def run(profile: dict, *, db_path: str, umkreis: int, size: int, max_pages: int,
        veroeffentlicht_seit: int, fetch_details: bool, dry_run: bool,
        sleep: float, roles: list[str] | None = None,
        locations: list[str] | None = None) -> dict:
    roles = roles or profile.get("target_roles") or []
    locations = locations or profile.get("target_locations") or []
    if not roles or not locations:
        print("no target_roles/target_locations to query", file=sys.stderr)
        return {"seen": 0, "inserted": 0, "duplicate": 0}

    session = requests.Session()
    conn = None if dry_run else db.connect(db_path)
    if conn is not None:
        db.init_db(conn)

    seen = inserted = duplicate = 0
    new_ids: list[tuple[int, str, str]] = []  # (job_id, source, refnr) for enrichment

    for role in roles:
        for location in locations:
            print(f"  fetching: {role!r} @ {location!r}")
            for job in fetch_bundesagentur(
                role, location, umkreis=umkreis, size=size, max_pages=max_pages,
                veroeffentlicht_seit=veroeffentlicht_seit, session=session, sleep=sleep,
            ):
                seen += 1
                job["hash"] = job_hash(job["source"], job["company"],
                                       job["title"], job["location"])
                if dry_run:
                    print(f"    - {job['title'][:60]:<60} | {job['company'] or '':<28} "
                          f"| {job['location']}")
                    continue
                job_id, was_new = db.insert_job(conn, job)
                if was_new:
                    inserted += 1
                    new_ids.append((job_id, job["source"], job["external_id"]))
                else:
                    duplicate += 1
            if sleep:
                time.sleep(sleep)

    # enrich only newly-inserted jobs with their description
    if fetch_details and not dry_run and new_ids:
        print(f"  enriching {len(new_ids)} new jobs with descriptions...")
        for job_id, source, refnr in new_ids:
            fetcher = DESCRIPTION_FETCHERS.get(source)
            if not fetcher:
                continue
            desc = fetcher(refnr, session)
            if desc:
                conn.execute(
                    "UPDATE jobs SET description = ?, updated_at = ? WHERE id = ?",
                    (desc, db.now_iso(), job_id),
                )
            if sleep:
                time.sleep(sleep)
        conn.commit()

    return {"seen": seen, "inserted": inserted, "duplicate": duplicate}


# --- CLI -------------------------------------------------------------------

def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="fetch jobs into the job-fetcher store")
    ap.add_argument("--db", default=db.DEFAULT_DB_PATH)
    ap.add_argument("--config", default=SEARCH_CONFIG_PATH, help="search_config.yaml path")
    ap.add_argument("--profile", default=PROFILE_PATH)
    ap.add_argument("--role", action="append", help="override config role (repeatable)")
    ap.add_argument("--location", action="append", help="override config location (repeatable)")
    ap.add_argument("--umkreis", type=int, default=None, help="search radius km")
    ap.add_argument("--size", type=int, default=None, help="results per page")
    ap.add_argument("--max-pages", type=int, default=None, help="pages per query")
    ap.add_argument("--published-since", type=int, default=None,
                    help="only jobs published within N days")
    ap.add_argument("--no-details", action="store_true", help="skip description enrichment")
    ap.add_argument("--dry-run", action="store_true", help="fetch+print, don't write DB")
    ap.add_argument("--sleep", type=float, default=0.3, help="politeness delay between calls")
    args = ap.parse_args(argv)

    # Resolution order for every setting: CLI flag > search_config.yaml > profile.yaml > default
    cfg = load_search_config(args.config)
    profile = load_profile(args.profile)

    def pick(cli_val, key, default):
        return cli_val if cli_val is not None else cfg.get(key, default)

    roles = args.role or cfg.get("roles") or profile.get("target_roles")
    locations = args.location or cfg.get("locations") or profile.get("target_locations")

    stats = run(
        profile,
        db_path=args.db,
        umkreis=pick(args.umkreis, "radius_km", 50),
        size=pick(args.size, "results_per_page", 25),
        max_pages=pick(args.max_pages, "max_pages", 2),
        veroeffentlicht_seit=pick(args.published_since, "published_within_days", 30),
        fetch_details=not args.no_details,
        dry_run=args.dry_run,
        sleep=args.sleep,
        roles=roles,
        locations=locations,
    )
    print(f"\ndone: seen={stats['seen']} inserted(new)={stats['inserted']} "
          f"duplicate={stats['duplicate']}"
          + ("  [dry-run: nothing written]" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
