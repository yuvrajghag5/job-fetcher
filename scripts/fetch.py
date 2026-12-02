#!/usr/bin/env python3
"""Fetch jobs into the SQLite store, from one or more pluggable sources.

Reads `roles` / `locations` / `sources` from search_config.yaml, queries each
enabled source, normalizes results, dedups on a hash of source+company+title+
location, and inserts NEW rows via db.py. Jobs without an inline description are
enriched afterwards from the source's detail endpoint.

Sources (registered in SOURCE_ITERATORS; add one by writing a generator with the
same signature and registering it there — the pipeline stays unchanged):
  bundesagentur  Bundesagentur fuer Arbeit "Jobsuche" API. Free, no key.
                 search  GET https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobs
                         header X-API-Key: jobboerse-jobsuche
                 detail  GET .../pc/v4/jobdetails/{base64(refnr)}
  arbeitnow      Arbeitnow job-board feed. Free, no key; filtered client-side.
                 GET https://www.arbeitnow.com/api/job-board-api
  jsearch        JSearch via RapidAPI = Google for Jobs (LinkedIn, Indeed, ...).
                 GET https://jsearch.p.rapidapi.com/search-v2  (cursor-paginated)
                 needs env JSEARCH_API_KEY (loaded from <root>/.env); skips if unset.

Standalone CLI (for testing):
    python fetch.py                                  # full run from search_config.yaml
    python fetch.py --source arbeitnow --dry-run     # one source, print, don't insert
    python fetch.py --role "Werkstudent Data Science" --location Mannheim
    python fetch.py --no-details                     # skip description enrichment
"""
from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
import os
import re
import sys
import time
from typing import Iterable, Iterator

import requests
import yaml
from requests.adapters import HTTPAdapter

try:                                            # urllib3 ships with requests
    from urllib3.util.retry import Retry
except Exception:                               # pragma: no cover
    Retry = None

# make db.py importable no matter the CWD
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import db  # noqa: E402

SKILL_ROOT = os.path.dirname(SCRIPT_DIR)
PROFILE_PATH = os.path.join(SKILL_ROOT, "assets", "profile", "profile.yaml")
# THE single place to edit what gets fetched (roles, locations, tuning).
SEARCH_CONFIG_PATH = os.path.join(SKILL_ROOT, "search_config.yaml")


def _load_dotenv(path: str) -> None:
    """Minimal .env loader (stdlib only): KEY=VALUE lines -> os.environ.
    Does not override variables already set in the real environment."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


# load <skill_root>/.env so keys like JSEARCH_API_KEY work without exporting them
_load_dotenv(os.path.join(SKILL_ROOT, ".env"))

BA_BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
BA_SEARCH = BA_BASE + "/pc/v4/jobs"
BA_DETAIL = BA_BASE + "/pc/v4/jobdetails/{refnr_b64}"
BA_PORTAL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"
# The Bundesagentur "Jobsuche" key is a PUBLIC, fixed value (same for everyone) —
# not a personal secret. Overridable via env var if you ever need to.
BA_API_KEY = os.environ.get("JOBSUCHE_API_KEY", "jobboerse-jobsuche")
BA_HEADERS = {"X-API-Key": BA_API_KEY, "Accept": "application/json"}

# JSearch (RapidAPI) — aggregates Google for Jobs incl. LinkedIn, Indeed, Glassdoor.
# Needs a free RapidAPI key in env var JSEARCH_API_KEY; the source skips itself if unset.
# v5 renamed the search endpoint to /search-v2 (cursor-paginated); /search is gone.
JSEARCH_URL = "https://jsearch.p.rapidapi.com/search-v2"
JSEARCH_HOST = "jsearch.p.rapidapi.com"

# Arbeitnow — free, no key. A rolling job-board feed (German/EU + remote) we filter
# client-side against the configured roles/locations.
ARBEITNOW_URL = "https://www.arbeitnow.com/api/job-board-api"

# Adzuna — aggregator with real German coverage. Free tier needs an app id + key
# (ADZUNA_APP_ID / ADZUNA_APP_KEY); the source skips itself if either is unset.
ADZUNA_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"

# locations that mean "no fixed place, work from home" -> query via arbeitszeit=ho
REMOTE_ALIASES = {"remote", "homeoffice", "home office", "home-office", "telearbeit"}

# Generic tokens dropped when deriving *distinctive domain* keywords from role
# strings — so feed filtering keys on the field words ("data", "marketing",
# "maschinenbau", ...), not on "engineer/werkstudent".
_ROLE_STOPWORDS = {
    "werkstudent", "working", "student", "intern", "internship", "praktikum",
    "praktikant", "w", "m", "d", "f", "x", "and", "&",
    "engineer", "engineering", "developer", "analyst", "consultant", "manager",
    "associate", "specialist", "lead", "senior", "junior",
}


def _strip_html(s: str) -> str:
    """Crude HTML -> text for feeds that return HTML descriptions."""
    import html as _html
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", _html.unescape(s)).strip()


def _role_keywords(roles: list[str]) -> set[str]:
    kws: set[str] = set()
    for r in roles:
        for w in re.split(r"[\s/,&()]+", r.lower()):
            if w and w not in _ROLE_STOPWORDS and len(w) > 1:
                kws.add(w)
    return kws


def _has_word(text: str, keywords) -> bool:
    """True if any keyword appears as a whole word (not a substring) in text."""
    return any(re.search(rf"\b{re.escape(k)}\b", text) for k in keywords)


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


def make_session(*, retries: int = 3, backoff: float = 0.6) -> requests.Session:
    """A requests Session that retries transient failures with exponential backoff.

    Retries on 429 and 5xx, honoring a Retry-After header, so one throttle or
    blip no longer drops an entire source page. Falls back to a plain session if
    urllib3's Retry is unavailable.
    """
    session = requests.Session()
    if Retry is not None:
        retry = Retry(
            total=retries, connect=retries, read=retries, status=retries,
            backoff_factor=backoff,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET"]),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
    return session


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


# --- source: JSearch (RapidAPI / Google for Jobs: LinkedIn, Indeed, Glassdoor) ---

def normalize_jsearch(it: dict, *, query_role: str) -> dict:
    location = ", ".join(p for p in (it.get("job_city"), it.get("job_country")) if p)
    if not location:
        location = it.get("job_location") or ("remote" if it.get("job_is_remote") else "")
    posted = it.get("job_posted_at_datetime_utc") or ""
    meta = {k: it.get(k) for k in ("job_publisher", "job_employment_type", "job_is_remote")}
    return {
        "source": "jsearch",
        "external_id": it.get("job_id"),
        "title": it.get("job_title") or "(untitled)",
        "company": it.get("employer_name"),
        "location": location,
        "url": it.get("job_apply_link") or it.get("job_google_link"),
        "posted_date": (posted[:10] or None),
        "description": (it.get("job_description") or "").strip() or None,
        "query_role": query_role,
        "raw_json": json.dumps(meta, ensure_ascii=False),
    }


def source_jsearch(roles, locations, *, session, settings):
    key = os.environ.get("JSEARCH_API_KEY")
    if not key:
        print("  [jsearch] skipped — set JSEARCH_API_KEY (free RapidAPI key) to enable",
              file=sys.stderr)
        return
    headers = {"X-RapidAPI-Key": key, "X-RapidAPI-Host": JSEARCH_HOST}
    country = settings.get("jsearch_country", "de")
    date_posted = settings.get("jsearch_date_posted", "month")
    num_pages = max(1, int(settings.get("jsearch_num_pages", 1)))
    sleep = settings.get("sleep", 0.3)
    for role in roles:
        for location in locations:
            remote = location.strip().lower() in REMOTE_ALIASES
            base = {"query": role if remote else f"{role} in {location}, Germany",
                    "country": country, "date_posted": date_posted}
            if remote:
                base["work_from_home"] = "true"
            print(f"  [jsearch] {role!r} @ {location!r}")
            cursor = None
            for _ in range(num_pages):   # /search-v2 is cursor-paginated
                params = dict(base, **({"cursor": cursor} if cursor else {}))
                try:
                    resp = session.get(JSEARCH_URL, params=params, headers=headers, timeout=30)
                except requests.RequestException as e:
                    print(f"    ! jsearch request failed: {e}", file=sys.stderr)
                    break
                if resp.status_code != 200:
                    print(f"    ! jsearch HTTP {resp.status_code} ({resp.text[:80]})", file=sys.stderr)
                    break
                data = resp.json().get("data") or {}
                jobs = data.get("jobs") if isinstance(data, dict) else (data or [])
                for it in (jobs or []):
                    yield normalize_jsearch(it, query_role=role)
                cursor = data.get("cursor") if isinstance(data, dict) else None
                if not cursor:
                    break
                if sleep:
                    time.sleep(sleep)
            if sleep:
                time.sleep(sleep)


# --- source: Arbeitnow (free, no key; a rolling feed filtered client-side) ----

def normalize_arbeitnow(it: dict, *, query_role: str) -> dict:
    ts = it.get("created_at")
    posted = None
    if isinstance(ts, (int, float)):
        posted = datetime.datetime.utcfromtimestamp(ts).date().isoformat()
    location = it.get("location") or ("remote" if it.get("remote") else "")
    meta = {k: it.get(k) for k in ("remote", "job_types", "tags")}
    return {
        "source": "arbeitnow",
        "external_id": it.get("slug"),
        "title": it.get("title") or "(untitled)",
        "company": it.get("company_name"),
        "location": location,
        "url": it.get("url"),
        "posted_date": posted,
        "description": _strip_html(it.get("description") or "") or None,
        "query_role": query_role,
        "raw_json": json.dumps(meta, ensure_ascii=False),
    }


def source_arbeitnow(roles, locations, *, session, settings):
    max_pages = int(settings.get("arbeitnow_max_pages", 3))
    sleep = settings.get("sleep", 0.3)
    keywords = _role_keywords(roles)
    loc_terms = [l.lower() for l in locations if l.strip().lower() not in REMOTE_ALIASES]
    want_remote = any(l.strip().lower() in REMOTE_ALIASES for l in locations)
    print(f"  [arbeitnow] scanning up to {max_pages} page(s), filtering by roles/locations")
    for page in range(1, max_pages + 1):
        try:
            resp = session.get(ARBEITNOW_URL, params={"page": page}, timeout=30)
        except requests.RequestException as e:
            print(f"    ! arbeitnow request failed: {e}", file=sys.stderr)
            return
        if resp.status_code != 200:
            print(f"    ! arbeitnow HTTP {resp.status_code}", file=sys.stderr)
            return
        items = resp.json().get("data") or []
        if not items:
            return
        for it in items:
            # Match domain keywords in TITLE + TAGS only (descriptions are too noisy).
            title_tags = (it.get("title") or "").lower() + " " + " ".join(it.get("tags") or []).lower()
            if keywords and not _has_word(title_tags, keywords):
                continue  # off-domain
            loc = (it.get("location") or "").lower()
            is_remote = bool(it.get("remote"))
            if loc_terms and not ((want_remote and is_remote)
                                  or any(t in loc for t in loc_terms)):
                continue  # wrong location
            matched = next((r for r in roles if _has_word(title_tags, _role_keywords([r]))),
                           roles[0] if roles else "")
            yield normalize_arbeitnow(it, query_role=matched)
        if sleep:
            time.sleep(sleep)


# --- source: Adzuna (aggregator; free app_id + app_key) --------------------

def normalize_adzuna(it: dict, *, query_role: str) -> dict:
    location = (it.get("location") or {}).get("display_name") or ""
    company = (it.get("company") or {}).get("display_name")
    posted = (it.get("created") or "")[:10] or None
    meta = {k: it.get(k) for k in ("contract_time", "contract_type")}
    meta["category"] = (it.get("category") or {}).get("label")
    return {
        "source": "adzuna",
        "external_id": str(it.get("id") or ""),
        "title": it.get("title") or "(untitled)",
        "company": company,
        "location": location,
        "url": it.get("redirect_url"),
        "posted_date": posted,
        "description": _strip_html(it.get("description") or "") or None,
        "query_role": query_role,
        "raw_json": json.dumps(meta, ensure_ascii=False),
    }


def source_adzuna(roles, locations, *, session, settings):
    app_id = os.environ.get("ADZUNA_APP_ID")
    app_key = os.environ.get("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        print("  [adzuna] skipped — set ADZUNA_APP_ID and ADZUNA_APP_KEY (free) to enable",
              file=sys.stderr)
        return
    country = settings.get("adzuna_country", "de")
    per_page = int(settings.get("adzuna_results_per_page", 25))
    max_pages = int(settings.get("adzuna_max_pages", 2))
    max_days = int(settings.get("veroeffentlicht_seit", 30))
    sleep = settings.get("sleep", 0.3)
    for role in roles:
        for location in locations:
            remote = location.strip().lower() in REMOTE_ALIASES
            print(f"  [adzuna] {role!r} @ {location!r}")
            for page in range(1, max_pages + 1):
                params = {
                    "app_id": app_id, "app_key": app_key,
                    "what": role, "results_per_page": per_page,
                    "max_days_old": max_days, "content-type": "application/json",
                }
                if not remote:
                    params["where"] = location
                    params["distance"] = int(settings.get("umkreis", 50))
                url = ADZUNA_URL.format(country=country, page=page)
                try:
                    resp = session.get(url, params=params, timeout=30)
                except requests.RequestException as e:
                    print(f"    ! adzuna request failed: {e}", file=sys.stderr)
                    break
                if resp.status_code != 200:
                    print(f"    ! adzuna HTTP {resp.status_code} ({resp.text[:80]})",
                          file=sys.stderr)
                    break
                results = resp.json().get("results") or []
                if not results:
                    break
                for it in results:
                    yield normalize_adzuna(it, query_role=role)
                if len(results) < per_page:
                    break
                if sleep:
                    time.sleep(sleep)
            if sleep:
                time.sleep(sleep)


# --- source: Bundesagentur (uniform wrapper over the per-query generator) -----

def source_bundesagentur(roles, locations, *, session, settings):
    for role in roles:
        for location in locations:
            print(f"  [bundesagentur] {role!r} @ {location!r}")
            yield from fetch_bundesagentur(
                role, location,
                umkreis=settings.get("umkreis", 50),
                size=settings.get("size", 25),
                max_pages=settings.get("max_pages", 2),
                veroeffentlicht_seit=settings.get("veroeffentlicht_seit", 30),
                session=session, sleep=settings.get("sleep", 0.3),
            )


# registry — map source name -> iterator(roles, locations, *, session, settings)
# To add a source: write a generator with this signature and register it here.
SOURCE_ITERATORS = {
    "bundesagentur": source_bundesagentur,
    "jsearch": source_jsearch,
    "arbeitnow": source_arbeitnow,
    "adzuna": source_adzuna,
}
# sources whose items arrive WITHOUT a description -> enriched after insert
DESCRIPTION_FETCHERS = {
    "bundesagentur": fetch_bundesagentur_description,
}


# --- pipeline --------------------------------------------------------------

def run(profile: dict, *, db_path: str, settings: dict, enabled_sources: list[str],
        fetch_details: bool, dry_run: bool, roles=None, locations=None) -> dict:
    roles = roles or profile.get("target_roles") or []
    locations = locations or profile.get("target_locations") or []
    if not roles or not locations:
        print("no roles/locations to query (set them in search_config.yaml)", file=sys.stderr)
        return {"seen": 0, "inserted": 0, "duplicate": 0, "per_source": {}}
    enabled_sources = enabled_sources or ["bundesagentur"]

    session = make_session()
    conn = None if dry_run else db.connect(db_path)
    if conn is not None:
        db.init_db(conn)

    sleep = settings.get("sleep", 0.3)
    seen = inserted = duplicate = 0
    to_enrich: list[tuple[int, str, str]] = []   # (job_id, source, external_id)
    per_source: dict[str, int] = {}

    for name in enabled_sources:
        fn = SOURCE_ITERATORS.get(name)
        if not fn:
            print(f"  ! unknown source {name!r} — skipping "
                  f"(known: {', '.join(SOURCE_ITERATORS)})", file=sys.stderr)
            continue
        print(f"\n== source: {name} ==")
        for job in fn(roles, locations, session=session, settings=settings):
            seen += 1
            per_source[job["source"]] = per_source.get(job["source"], 0) + 1
            job["hash"] = job_hash(job["source"], job["company"], job["title"], job["location"])
            if dry_run:
                print(f"    - [{job['source']}] {(job['title'] or '')[:50]:<50} | "
                      f"{(job['company'] or '')[:22]:<22} | {job['location']}")
                continue
            job_id, was_new = db.insert_job(conn, job)
            if was_new:
                inserted += 1
                if not job.get("description"):
                    to_enrich.append((job_id, job["source"], job["external_id"]))
            else:
                duplicate += 1

    if fetch_details and not dry_run and to_enrich:
        print(f"\n  enriching {len(to_enrich)} new jobs with descriptions...")
        for job_id, source, ext in to_enrich:
            fetcher = DESCRIPTION_FETCHERS.get(source)
            if not fetcher:
                continue
            desc = fetcher(ext, session)
            if desc:
                conn.execute("UPDATE jobs SET description = ?, updated_at = ? WHERE id = ?",
                             (desc, db.now_iso(), job_id))
            if sleep:
                time.sleep(sleep)
        conn.commit()

    return {"seen": seen, "inserted": inserted, "duplicate": duplicate, "per_source": per_source}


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
    ap.add_argument("--source", action="append",
                    help=f"override enabled sources (repeatable; known: "
                         f"{', '.join(SOURCE_ITERATORS)})")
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
    enabled_sources = args.source or cfg.get("sources") or ["bundesagentur"]

    settings = {
        "sleep": args.sleep,
        # bundesagentur
        "umkreis": pick(args.umkreis, "radius_km", 50),
        "size": pick(args.size, "results_per_page", 25),
        "max_pages": pick(args.max_pages, "max_pages", 2),
        "veroeffentlicht_seit": pick(args.published_since, "published_within_days", 30),
        # jsearch (RapidAPI)
        "jsearch_country": cfg.get("jsearch_country", "de"),
        "jsearch_date_posted": cfg.get("jsearch_date_posted", "month"),
        "jsearch_num_pages": cfg.get("jsearch_num_pages", 1),
        # arbeitnow
        "arbeitnow_max_pages": cfg.get("arbeitnow_max_pages", 3),
        # adzuna (RapidAPI-free aggregator; needs ADZUNA_APP_ID + ADZUNA_APP_KEY)
        "adzuna_country": cfg.get("adzuna_country", "de"),
        "adzuna_results_per_page": cfg.get("adzuna_results_per_page", 25),
        "adzuna_max_pages": cfg.get("adzuna_max_pages", 2),
    }

    stats = run(
        profile,
        db_path=args.db,
        settings=settings,
        enabled_sources=enabled_sources,
        fetch_details=not args.no_details,
        dry_run=args.dry_run,
        roles=roles,
        locations=locations,
    )
    by_src = "  ".join(f"{k}={v}" for k, v in stats.get("per_source", {}).items())
    print(f"\ndone: seen={stats['seen']} inserted(new)={stats['inserted']} "
          f"duplicate={stats['duplicate']}"
          + (f"  [{by_src}]" if by_src else "")
          + ("  [dry-run: nothing written]" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
