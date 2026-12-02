#!/usr/bin/env python3
"""ATS keyword check — run before marking a job TAILORED.

Reports TWO honest numbers, kept clearly separate:

  1. SELF-COVERAGE — of the candidate's *real* skills that this posting asks for,
     how many did the tailored CV actually surface? This is the under-selling
     guard: a genuine skill left off the CV is a silent loss. It never invents
     skills; the keyword universe is the candidate's own profile.yaml, so
     "missing" always means "you have it — put it back on the CV", never "claim
     something you don't have".

  2. JD-FIT — of the hard skills this posting *names*, how many does the candidate
     actually possess? This is the competitiveness signal. The shortfall is the
     "posting also asks for" list — real gaps to be aware of, never to fabricate.

Read self-coverage as "did I sell what I have?" and JD-fit as "how much of what
they want do I have?". They answer different questions; don't conflate them.

Things worth knowing:
  • The field vocabulary is profile-driven. profile.yaml -> `domain:` (written at
    onboarding) lists the hard skills postings in the candidate's field name, broad
    domain signals, German wordings and adjacencies; see load_vocab(). A profile
    without `domain:` falls back to the built-in data/AI/software lists.
  • German postings are matched too. profile.yaml is English but most postings are
    not, so the synonyms map skills to common German wordings, umlauts/eszett are
    folded automatically (ä→ae, ß→ss …), and the domain signals catch narrative
    German JDs that describe the field without listing hard-skill tokens.
  • NO hard-skill overlap is reported as undefined, never as 100%. But it is NOT
    automatically called "off-domain": if the JD carries domain signals it is flagged
    as an on-domain narrative posting to review by eye, not dismissed.
  • A percentage built on a tiny denominator (1–2 skills) is flagged low-confidence.
  • --pdf checks the *rendered* PDF, not just cv.md, so skills that a fancy layout
    silently drops during PDF parsing are caught — that parse step is where real ATS
    most often lose people.

    python scripts/ats_check.py <job_id>                  # checks applications/<id>/cv.md
    python scripts/ats_check.py <job_id> --cv path/to/cv.md
    python scripts/ats_check.py <job_id> --pdf path/to/cv.pdf   # also check the PDF text
    python scripts/ats_check.py <job_id> --min 0.7        # exit 1 if self-coverage below

This file also holds the deterministic TARGETING + ACCURACY gates (subcommands):

    python scripts/ats_check.py match  <job_id>          # score_match -> Match Report,
                                                         # gate below min_match_score
    python scripts/ats_check.py match  <job_id> --dry-run  # score + report, submit nothing
    python scripts/ats_check.py verify <job_id>          # anti-fabrication + ATS lint;
                                                         # exit 1 (do NOT apply) on any miss

`match` scores the JD's must-haves/nice-to-haves against skills the candidate
GENUINELY has (exact overlap only; Flask != FastAPI), factors in commute/remote
location fit, and auto-queues sub-threshold jobs as SKIPPED_LOW_MATCH. `verify`
enforces that every number/date/metric/technology in the tailored CV and cover
letter traces back to master_cv.md. Accuracy is the hard gate: a mismatch fails.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import shutil
import sys
from datetime import date

import yaml

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import db  # noqa: E402

SKILL_ROOT = os.path.dirname(SCRIPT_DIR)
PROFILE_PATH = os.path.join(SKILL_ROOT, "assets", "profile", "profile.yaml")
MASTER_CV_PATH = os.path.join(SKILL_ROOT, "assets", "profile", "master_cv.md")

# ---------------------------------------------------------------------------
#  FIELD VOCABULARY  -  profile-driven, with a built-in data/AI/software fallback
# ---------------------------------------------------------------------------
# The word lists below (hard skills a posting may name, broad domain signals,
# German wordings, adjacencies) are FIELD-SPECIFIC. A mechanical engineer, a
# marketing student and a data scientist each need different ones. So the active
# vocabulary comes from profile.yaml -> `domain:` (written during onboarding, see
# SKILL.md step 0), via load_vocab(profile):
#
#   domain:
#     field_skills: [...]        # hard skills/tools postings in the field name
#     signals: [...]             # broad EN + DE terms that say "this is my field"
#     synonyms: {skill: [...]}   # German/variant wordings of the candidate's skills
#     adjacent: {jd_skill: [...]}# near-misses to LABEL (never credit)
#     include_builtin_vocab: false  # true = also merge the BUILTIN_* lists below
#
# A profile with NO `domain:` section uses the BUILTIN_* lists unchanged, so older
# profiles behave exactly as before.

# Built-in data/AI/software stack terms. Any of these the posting names that is NOT
# in the candidate's profile becomes a "posting also asks for" gap (informational -
# never added to the CV).
BUILTIN_COMMON_SKILLS = {
    # languages / core
    "python", "r", "sql", "java", "scala", "c++", "c#", "javascript", "typescript",
    "node.js", "go", "golang", "rust", "bash", "shell scripting", "powershell", "vba",
    # ml / ai
    "scikit-learn", "scikit-image", "pytorch", "tensorflow", "keras", "xgboost",
    "lightgbm", "pandas", "numpy", "opencv", "yolo", "deep learning",
    "machine learning", "computer vision", "nlp",
    # llm / agents
    "langchain", "llamaindex", "ragflow", "llm", "rag", "hugging face",
    "transformers", "openai", "mcp", "vapi",
    # data platforms / warehouses
    "spark", "pyspark", "hadoop", "airflow", "dbt", "kafka", "snowflake",
    "databricks", "bigquery", "redshift", "athena", "etl", "elt",
    # cloud / infra
    "aws", "azure", "gcp", "google cloud", "docker", "kubernetes", "terraform",
    "git", "github actions", "ci/cd", "mlflow",
    # bi / reporting / low-code
    "power bi", "power query", "powerquery", "dax", "tableau", "looker", "qlik",
    "excel", "vlookup", "pivot tables", "sharepoint", "mendix", "make.com", "n8n",
    "zapier", "cognigy", "dialogflow",
    # databases
    "mongodb", "postgresql", "mysql", "redis", "neo4j", "elasticsearch",
    # web / api
    "fastapi", "flask", "django", "streamlit", "rest api", "graphql",
    "next.js", "react", "vue", "angular", "svelte",
    # business systems
    "sap", "salesforce", "hubspot", "pipedrive",
}

# Short, ambiguous tokens that collide with ordinary prose ("go", the letter "r").
# For the gaps list they are only counted when they appear in the ORIGINAL
# (case-sensitive) description in a recognisable tech surface form — never from
# lowercase running text. Maps the token -> the surface forms that count.
AMBIGUOUS_SHORT = {
    "r": ("R",),
    "go": ("Go", "Golang", "GoLang"),
    "c": ("C",),
}

# Broad domain terms (EN + DE). Used only when there is NO hard-skill overlap, to
# tell a genuinely off-domain posting apart from an on-domain one written as German
# narrative prose that simply never lists tool names. (Built-in = data/AI.)
BUILTIN_DOMAIN_SIGNALS = {
    "data science", "data analytics", "data analysis", "machine learning",
    "artificial intelligence", "analytics", "statistics", "data mining",
    "datenanalyse", "datenanalysen", "datenauswertung", "datengetrieben",
    "kuenstliche intelligenz", "maschinelles lernen", "statistik",
    "datenwissenschaft", "big data", "business intelligence",
}

# German (and common variant) wordings for skills the candidate genuinely has.
# Umlauts/eszett are folded by _fold(), so ascii spellings here match both forms.
BUILTIN_SKILL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "machine learning": ("maschinelles lernen", "maschinellem lernen", "ml-modelle"),
    "deep learning": ("tiefes lernen", "neuronale netze", "neuronalen netzen"),
    "computer vision": ("bildverarbeitung", "maschinelles sehen", "bilderkennung"),
    "nlp": ("sprachverarbeitung", "computerlinguistik", "textanalyse"),
    "statistical analysis": ("statistische analyse", "statistische auswertung",
                             "statistik", "statistischen methoden"),
    "etl": ("datenpipelines", "datenpipeline", "datenaufbereitung", "datenintegration"),
    "data engineering": ("datentechnik", "dateningenieurwesen"),
    "databases": ("datenbanken", "datenbank", "datenbankabfragen"),
    "sql": ("datenbankabfragen",),
    "rest apis": ("schnittstellen", "rest-api", "rest-apis", "api-anbindungen"),
    "flask": ("backend",),
    "docker": ("container", "containerisierung"),
    "feature engineering": ("merkmalsextraktion",),
    "model evaluation": ("modellbewertung", "modellevaluation", "validierung"),
    "k-means": ("clustering", "segmentierung", "kundensegmentierung"),
    "dbscan": ("clustering", "anomalieerkennung", "ausreissererkennung"),
    "outlier detection": ("anomalieerkennung", "ausreissererkennung", "ausreisser"),
    "retrieval-augmented generation (rag)": ("rag",),
    "llm application design": ("sprachmodelle", "grosse sprachmodelle", "llms"),
    "multi-agent architecture": ("ki-agenten", "agentensysteme", "agenten"),
    "automation": ("automatisierung", "prozessautomatisierung"),
    "data cleaning": ("datenbereinigung", "datenpflege", "datenqualitaet"),
    "dashboards": ("dashboard", "berichtswesen", "auswertungen", "visualisierung",
                   "reporting"),
    "tableau": ("visualisierung",),
    "linux": ("unix",),
}

# A skill the JD demands vs. the closest thing the candidate actually has. Only
# used to LABEL a miss as "adjacent" in the match report -- it never earns points.
BUILTIN_ADJACENT: dict[str, tuple[str, ...]] = {
    "fastapi": ("flask",),
    "postgresql": ("mysql", "mongodb"),
    "typescript": ("javascript",),
    "next.js": ("javascript", "react"),
    "react": ("javascript",),
    "kubernetes": ("docker",),
    "django": ("flask",),
    "redshift": ("sql",),
    "snowflake": ("sql",),
}

# Extra technology names the anti-fabrication check polices on top of the
# common-skills list (they show up in CVs but are not JD-gap material).
BUILTIN_TECH_EXTRA = {
    "next.js", "react", "vue", "angular", "svelte", "ssh", "linux", "unix",
    "chromadb", "langchain", "llamaindex", "yolov9", "yolo", "cuda", "vader",
    "pydantic", "outlines", "plotly", "fastf1", "tabpy", "tableau prep",
    "hugging face", "joblib", "docker swarm", "rest api", "vector search",
    "embeddings",
}

# Back-compat aliases: older code/tests may reference these names directly.
COMMON_SKILLS = BUILTIN_COMMON_SKILLS
DOMAIN_SIGNALS = BUILTIN_DOMAIN_SIGNALS
SKILL_SYNONYMS = BUILTIN_SKILL_SYNONYMS
ADJACENT = BUILTIN_ADJACENT
TECH_VOCAB = BUILTIN_COMMON_SKILLS | BUILTIN_TECH_EXTRA


def _fold(s: str) -> str:
    """Lowercase and fold German umlauts/eszett to ascii so 'Ausreißer' and
    'ausreisser' (and umlaut vs. plain vowels) match the same."""
    s = s.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return s


def _as_list(node) -> list[str]:
    """A YAML value that should be a list of strings (a lone string is allowed)."""
    if node is None:
        return []
    if isinstance(node, (str, int, float)):
        node = [node]
    return [str(x).strip() for x in node if str(x).strip()]


def load_vocab(profile: dict | None) -> dict:
    """The active field vocabulary for this candidate (see FIELD VOCABULARY above).

    Returns {'common', 'signals', 'synonyms', 'adjacent', 'tech'}. Profile entries
    come first; the built-in data/AI/software lists are merged in when the profile
    defines no field vocabulary of its own (no `domain:` section, or only empty
    lists - back-compat) or sets include_builtin_vocab: true."""
    dom = (profile or {}).get("domain") or {}
    has_own = any(dom.get(k) for k in ("field_skills", "signals", "synonyms", "adjacent"))
    use_builtin = bool(dom.get("include_builtin_vocab")) or not has_own

    common = {s.lower() for s in _as_list(dom.get("field_skills"))}
    signals = {s.lower() for s in _as_list(dom.get("signals"))}
    synonyms: dict[str, tuple[str, ...]] = {}
    for k, v in (dom.get("synonyms") or {}).items():
        synonyms[str(k).strip().lower()] = tuple(s.lower() for s in _as_list(v))
    adjacent: dict[str, tuple[str, ...]] = {}
    for k, v in (dom.get("adjacent") or {}).items():
        adjacent[str(k).strip().lower()] = tuple(s.lower() for s in _as_list(v))

    # Fabrication policing only flags terms absent from master_cv.md, so a wider
    # list is strictly safer: always include the built-in tech names too (minus the
    # ambiguous short tokens, which would fire on ordinary prose like "to go").
    tech = set(common) | {t for t in BUILTIN_COMMON_SKILLS | BUILTIN_TECH_EXTRA
                          if t not in AMBIGUOUS_SHORT}
    if use_builtin:
        common |= BUILTIN_COMMON_SKILLS
        signals |= BUILTIN_DOMAIN_SIGNALS
        for k, v in BUILTIN_SKILL_SYNONYMS.items():
            synonyms[k] = tuple(dict.fromkeys(synonyms.get(k, ()) + v))
        for k, v in BUILTIN_ADJACENT.items():
            adjacent[k] = tuple(dict.fromkeys(adjacent.get(k, ()) + v))
        tech |= BUILTIN_COMMON_SKILLS | BUILTIN_TECH_EXTRA
    return {"common": common, "signals": signals, "synonyms": synonyms,
            "adjacent": adjacent, "tech": tech}


def flatten_skills(profile: dict) -> set[str]:
    """Every skill string under profile['skills'], however it is nested."""
    out: set[str] = set()

    def walk(node):
        if isinstance(node, str):
            out.add(node.strip())
        elif isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            for key, val in node.items():
                # category keys ('machine_learning') are real skill phrases too
                out.add(str(key).replace("_", " ").strip())
                walk(val)

    walk(profile.get("skills", {}))
    return {s for s in out if s and len(s) > 1}


def mentions(text: str, kw: str) -> bool:
    """Whole-token match for alnum-bounded keywords; substring for the rest
    (so 'scikit-learn', 'c++', 'power bi' still match sensibly). Umlaut-folded
    on both sides."""
    t, k = _fold(text), _fold(kw.strip())
    if not k:
        return False
    if k[0].isalnum() and k[-1].isalnum():
        return re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", t) is not None
    return k in t


def short_token_present(orig_desc: str, tok: str) -> bool:
    """Ambiguous short token ('r', 'go', 'c') counts only when it appears in the
    ORIGINAL (case-sensitive) text as a recognisable tech surface form, not from
    lowercase prose. Trailing + / # excluded so 'C' does not fire on 'C++'/'C#'."""
    for surf in AMBIGUOUS_SHORT.get(tok, ()):
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(surf)}(?![A-Za-z0-9+#])", orig_desc):
            return True
    return False


def synonyms_for(skill: str, synonyms: dict | None = None) -> tuple[str, ...]:
    """German/variant wordings for a profile skill, matched by substring so
    'Retrieval-Augmented Generation (RAG)' picks up the 'rag' entry. `synonyms` is
    the active vocabulary's map (load_vocab); defaults to the built-in one."""
    table = BUILTIN_SKILL_SYNONYMS if synonyms is None else synonyms
    s = skill.lower()
    out: list[str] = []
    for key, alts in table.items():
        if key in s or s in key:
            out.extend(alts)
    return tuple(dict.fromkeys(out))


def mentions_skill(text: str, skill: str, synonyms: dict | None = None) -> bool:
    """True if the text names this skill in English or a known German wording."""
    if mentions(text, skill):
        return True
    return any(mentions(text, alt) for alt in synonyms_for(skill, synonyms))


def gap_present(desc: str, term: str) -> bool:
    """Does the posting name this field-skills term? Ambiguous short tokens go
    through the stricter case-sensitive surface-form check."""
    if term in AMBIGUOUS_SHORT:
        return short_token_present(desc, term)
    return mentions(desc, term)


# ===========================================================================
#  MATCH SCORING  (score_match) + LOCATION FIT  -- the targeting gate
# ===========================================================================
# Deterministic, exact-only overlap of the JD's requirements against skills the
# candidate GENUINELY has (from profile.yaml). No fuzzy credit inflates the score:
# Flask != FastAPI, MySQL != PostgreSQL, JS != TS. Where a genuine adjacency
# exists it is surfaced as "adjacent (not counted)", never as a match.

MATCH_WEIGHTS = {"must": 70, "nice": 20, "location": 10}

# (Adjacency labels live in the field vocabulary: BUILTIN_ADJACENT / profile
# domain.adjacent, see load_vocab.)

# Coordinates (lat, lon) for common German cities. Keys are umlaut-folded
# lowercase (see _fold). Enough for a haversine commute-distance estimate with no
# geocoding dependency; unknown cities fall back to a neutral location score.
# A candidate elsewhere adds their own under profile.yaml -> matching.city_coords
# (e.g. {"Graz": [47.07, 15.44]}), which extends this table.
CITY_COORDS = {
    "mannheim": (49.4875, 8.4660), "heidelberg": (49.3988, 8.6724),
    "ludwigshafen": (49.4741, 8.4400), "karlsruhe": (49.0069, 8.4037),
    "darmstadt": (49.8728, 8.6512), "frankfurt": (50.1109, 8.6821),
    "stuttgart": (48.7758, 9.1829), "mainz": (49.9929, 8.2473),
    "wiesbaden": (50.0782, 8.2398), "walldorf": (49.3050, 8.6428),
    "muenchen": (48.1351, 11.5820), "munich": (48.1351, 11.5820),
    "berlin": (52.5200, 13.4050), "koeln": (50.9375, 6.9603),
    "cologne": (50.9375, 6.9603), "hamburg": (53.5511, 9.9937),
    "duesseldorf": (51.2277, 6.7735), "nuernberg": (49.4521, 11.0767),
    "nuremberg": (49.4521, 11.0767), "leipzig": (51.3397, 12.3731),
    "dresden": (51.0504, 13.7373), "bremen": (53.0793, 8.8017),
    "hannover": (52.3759, 9.7320), "dortmund": (51.5136, 7.4653),
    "essen": (51.4556, 7.0116), "bonn": (50.7374, 7.0982),
    "ulm": (48.4011, 9.9876), "freiburg": (47.9990, 7.8421),
    "augsburg": (48.3705, 10.8978), "ingolstadt": (48.7665, 11.4258),
    "aachen": (50.7753, 6.0839), "muenster": (51.9607, 7.6261),
    "kaiserslautern": (49.4401, 7.7491), "saarbruecken": (49.2402, 6.9969),
    "neckarsulm": (49.1897, 9.2255), "boeblingen": (48.6851, 9.0110),
    "sindelfingen": (48.7133, 9.0027), "worms": (49.6392, 8.3599),
    "speyer": (49.3172, 8.4310),
}

REMOTE_MARKERS = ("remote", "home office", "homeoffice", "home-office",
                  "remote-friendly", "fully remote", "work from home", "telearbeit",
                  "ortsunabhaengig", "remote-first")

# Section markers that split a JD into hard requirements vs. nice-to-haves.
MUST_MARKERS = ("must-have", "must have", "requirements", "required", "your profile",
                "what you bring", "what you'll bring", "what you will bring",
                "we're looking for", "we are looking for", "qualifications",
                "you have", "you bring", "dein profil", "das bringst du mit",
                "anforderungen", "wir erwarten", "was du mitbringst", "your skills")
NICE_MARKERS = ("nice-to-have", "nice to have", "preferred", "bonus", "desirable",
                "ideally", "a plus", "von vorteil", "wünschenswert", "idealerweise",
                "pluspunkt", "gerne auch")
END_MARKERS = ("what we offer", "we offer", "what you'll get", "what you will get",
               "benefits", "perks", "about us", "about the company", "was wir bieten",
               "wir bieten", "unser angebot", "why join", "what we provide")


def haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance in km between two (lat, lon) points."""
    r = 6371.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dphi = math.radians(b[0] - a[0])
    dlmb = math.radians(b[1] - a[1])
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def coords_table(profile: dict | None) -> dict:
    """CITY_COORDS extended with the candidate's own matching.city_coords."""
    extra = ((profile or {}).get("matching") or {}).get("city_coords") or {}
    table = dict(CITY_COORDS)
    for name, ll in extra.items():
        try:
            table[_fold(str(name).strip())] = (float(ll[0]), float(ll[1]))
        except (TypeError, ValueError, IndexError):
            continue  # malformed entry: ignore rather than crash the gate
    return table


def city_coords(name: str | None, table: dict | None = None) -> tuple[float, float] | None:
    """Best-effort (lat, lon) for a location string; None if no known city matches."""
    if not name:
        return None
    table = CITY_COORDS if table is None else table
    folded = _fold(name)
    # longest key first so 'ludwigshafen' wins over a hypothetical shorter substring
    for key in sorted(table, key=len, reverse=True):
        if re.search(rf"(?<![a-z]){re.escape(key)}(?![a-z])", folded):
            return table[key]
    return None


def _find_first(text_low: str, markers) -> int | None:
    idxs = [text_low.find(m) for m in markers]
    idxs = [i for i in idxs if i >= 0]
    return min(idxs) if idxs else None


def parse_requirements(desc: str) -> dict:
    """Split a JD into must-have / nice-to-have / neutral text spans.

    Heuristic but deterministic: locate the first MUST and NICE section headers and
    slice between them (ending at a benefits/'what we offer' marker). If the JD has
    no must-have header at all, everything outside the nice-to-have span is treated
    as must-have, so a short JD still gates on its stated skills.
    """
    low = desc.lower()  # length-preserving (fold would expand umlauts and shift slices)
    mi = _find_first(low, MUST_MARKERS)
    ni = _find_first(low, NICE_MARKERS)
    ei = _find_first(low, END_MARKERS)

    def span_end(start: int) -> int:
        ends = [e for e in (ni, ei) if e is not None and e > start]
        return min(ends) if ends else len(desc)

    nice_text = desc[ni:span_end(ni)] if ni is not None else ""
    if mi is not None:
        must_text = desc[mi:span_end(mi)]
    else:
        # no explicit must-have header: must = whole JD minus the nice-to-have span
        must_text = (desc[:ni] + desc[span_end(ni):]) if ni is not None else desc
    neutral_text = desc  # full text, for domain-signal awareness only
    return {"must": must_text, "nice": nice_text, "neutral": neutral_text}


def leaf_skills(profile: dict) -> set[str]:
    """Only the real skill strings under profile['skills'] -- NOT the category keys.
    The match gate must not credit a generic category name ('backend', 'web') that
    happens to appear in a JD, so it scores against leaf skills only."""
    out: set[str] = set()

    def walk(node):
        if isinstance(node, str):
            out.add(node.strip())
        elif isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            for v in node.values():            # skip the category KEYS on purpose
                walk(v)

    walk(profile.get("skills", {}))
    return {s for s in out if s and len(s) > 1}


def _section_hits(text: str, skills: set[str],
                  common: set[str] | None = None) -> tuple[list[str], list[str]]:
    """(candidate skills this span names, required skills it names that the candidate
    does NOT have). EXACT matching only -- no domain-synonym or adjacency credit:
    a requirement counts as MISSING unless the candidate genuinely has that same
    skill, so JD 'PostgreSQL' is missing though the candidate has 'SQL', and
    'FastAPI' is missing though they have 'Flask'. (Whole-word matching still credits
    the profile's 'REST APIs' against a JD 'REST API'.) `common` is the active
    field-skills list (load_vocab); defaults to the built-in one."""
    common = BUILTIN_COMMON_SKILLS if common is None else common
    joined = " " + " ".join(sorted(skills)) + " "
    matched = sorted({s for s in skills if mentions(text, s)}, key=str.lower)
    gaps = sorted({c for c in common
                   if gap_present(text, c) and not mentions(joined, c)},
                  key=str.lower)
    return matched, gaps


def location_fit(job, profile: dict) -> dict:
    """Score how reachable the role is (0..1) from the candidate's base, honoring
    remote_only / relocation / commute_radius_km from profile.yaml['matching']."""
    m = profile.get("matching") or {}
    # Accept either contact.city or contact.location (the example profile ships
    # `location`). No hardcoded city fallback: an unknown base degrades to
    # "location not recognized - not penalized" rather than silently measuring
    # every commute from someone else's home town.
    contact = profile.get("contact") or {}
    base_name = (m.get("base_location") or contact.get("city")
                 or contact.get("location") or "")
    radius = float(m.get("commute_radius_km", 50))
    remote_only = bool(m.get("remote_only", False))
    relocation = bool(m.get("relocation", False))

    loc_str = job["location"] or ""
    text = _fold(loc_str + " " + (job["description"] or "")[:600])
    is_remote = any(mk in text for mk in REMOTE_MARKERS)
    is_hybrid = "hybrid" in text
    table = coords_table(profile)
    base = city_coords(base_name, table)
    jc = city_coords(loc_str, table) or city_coords((job["description"] or "")[:400], table)
    dist = round(haversine(base, jc)) if (base and jc) else None

    if remote_only and not is_remote:
        return dict(fit=0.0, hard_fail=True, distance_km=dist, base=base_name,
                    is_remote=is_remote, is_hybrid=is_hybrid,
                    verdict="remote_only is set but this role is not remote")
    if is_remote:
        return dict(fit=1.0, hard_fail=False, distance_km=dist, base=base_name,
                    is_remote=True, is_hybrid=is_hybrid, verdict="remote / remote-friendly")
    if relocation:
        return dict(fit=1.0, hard_fail=False, distance_km=dist, base=base_name,
                    is_remote=False, is_hybrid=is_hybrid,
                    verdict="relocation allowed - location not penalized")
    if jc is None:
        return dict(fit=0.6, hard_fail=False, distance_km=None, base=base_name,
                    is_remote=False, is_hybrid=is_hybrid,
                    verdict="location not recognized - not penalized")
    if dist <= radius:
        return dict(fit=1.0, hard_fail=False, distance_km=dist, base=base_name,
                    is_remote=False, is_hybrid=is_hybrid,
                    verdict=f"~{dist} km from {base_name} (within {int(radius)} km)")
    if is_hybrid:
        return dict(fit=0.25, hard_fail=False, distance_km=dist, base=base_name,
                    is_remote=False, is_hybrid=True,
                    verdict=f"hybrid but ~{dist} km from {base_name} (> {int(radius)} km)")
    return dict(fit=0.0, hard_fail=True, distance_km=dist, base=base_name,
                is_remote=False, is_hybrid=False,
                verdict=f"on-site ~{dist} km from {base_name} (> {int(radius)} km), no relocation")


def score_match(job, profile: dict) -> dict:
    """Deterministic 0-100 match score + structured breakdown. Exact overlap only."""
    desc = job["description"] or ""
    skills = leaf_skills(profile)              # leaf skills only (no category keys)
    vocab = load_vocab(profile)                # field-specific requirement vocabulary
    reqs = parse_requirements(desc)

    must_matched, must_missing = _section_hits(reqs["must"], skills, vocab["common"])
    nice_matched, nice_missing = _section_hits(reqs["nice"], skills, vocab["common"])

    # must-have coverage; if the must span names no hard skills, fall back to
    # whole-JD coverage so a narrative JD still produces a number.
    must_total = len(must_matched) + len(must_missing)
    if must_total:
        must_frac = len(must_matched) / must_total
    else:
        all_matched, all_gaps = _section_hits(desc, skills, vocab["common"])
        denom = len(all_matched) + len(all_gaps)
        must_frac = (len(all_matched) / denom) if denom else 0.4  # thin JD: neutral-ish

    nice_total = len(nice_matched) + len(nice_missing)
    nice_frac = (len(nice_matched) / nice_total) if nice_total else 0.0

    loc = location_fit(job, profile)

    score = (MATCH_WEIGHTS["must"] * must_frac
             + MATCH_WEIGHTS["nice"] * nice_frac
             + MATCH_WEIGHTS["location"] * loc["fit"])
    score = int(round(score))
    if loc["hard_fail"]:                       # wrong-city on-site can't sneak through
        score = min(score, 50)
    score = max(0, min(100, score))

    # label the misses that are "adjacent, not exact" (never counted as a match)
    prof_lower = {s.lower() for s in skills}
    adjacent = {}
    for miss in must_missing + nice_missing:
        near = [a for a in vocab["adjacent"].get(miss, ()) if a in prof_lower
                or any(a in s.lower() for s in skills)]
        if near:
            adjacent[miss] = near

    return {
        "score": score, "must_frac": must_frac, "nice_frac": nice_frac,
        "must_matched": must_matched, "must_missing": must_missing,
        "nice_matched": nice_matched, "nice_missing": nice_missing,
        "adjacent": adjacent, "location": loc,
    }


def build_match_report(job, m: dict, min_score: int) -> str:
    """A human-readable Match Report (markdown) explaining the score."""
    loc = m["location"]
    verdict = "PASS" if m["score"] >= min_score else "BELOW THRESHOLD -> skip"
    out = [
        f"# Match Report - job {job['id']}",
        "",
        f"**{job['title']}** at **{job['company']}**  ({job['location'] or 'location n/a'})",
        "",
        f"## Match score: {m['score']} / 100  (threshold {min_score}: {verdict})",
        "",
        f"- must-have coverage: {round(m['must_frac'] * 100)}%",
        f"- nice-to-have coverage: {round(m['nice_frac'] * 100)}%",
        f"- location fit: {round(loc['fit'] * 100)}% - {loc['verdict']}",
        "",
        "## Must-haves",
        "- matched: " + (", ".join(m["must_matched"]) or "(none detected)"),
        "- **MISSING: " + (", ".join(m["must_missing"]) or "(none)") + "**",
        "",
        "## Nice-to-haves",
        "- matched: " + (", ".join(m["nice_matched"]) or "(none detected)"),
        "- missing: " + (", ".join(m["nice_missing"]) or "(none)"),
    ]
    if m["adjacent"]:
        out += ["", "## Adjacent (NOT counted as a match - do not claim these)"]
        for miss, near in m["adjacent"].items():
            out.append(f"- JD wants **{miss}**; you have the adjacent {', '.join(near)}")
    return "\n".join(out) + "\n"


# ===========================================================================
#  ANTI-FABRICATION  (verify_no_fabrication) + ATS LINT
# ===========================================================================
# Every number, year, %/metric and named technology in a GENERATED document must
# trace back to master_cv.md (or to allow-listed profile.yaml / letter-date values).
# Accuracy is a hard gate: on any mismatch the generation fails and is not applied.

# numbers: 8, 455, 2,455, 1.4, 8.74  (thousands commas normalized away)
NUM_RE = re.compile(r"\d[\d.,]*\d|\d")
# date-shaped tokens are stripped before number policing (letter date, ISO dates)
DATE_RE = re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{4}/\d{1,2}/\d{1,2}\b")

# Technology vocabulary policed by verify = load_vocab(profile)["tech"]: the
# profile's field skills plus the built-in tech names (always on - see load_vocab).


def _norm_num(s: str) -> str:
    return s.strip(" .,").replace(",", "")


def profile_allowlist_numbers(profile: dict) -> set[str]:
    """Numbers that legitimately appear in generated docs but come from profile.yaml
    (phone, hours, grade, GPA, postcode, DOB) rather than master_cv.md."""
    allowed: set[str] = set()

    def walk(node):
        if isinstance(node, (str, int, float)):
            for tok in NUM_RE.findall(str(node)):
                allowed.add(_norm_num(tok))
        elif isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)

    walk(profile)
    return allowed


def verify_no_fabrication(master: str, generated: str, profile: dict | None = None,
                          allow_text: str = "") -> tuple[bool, dict]:
    """Confirm every number/metric and named technology in `generated` traces to
    `master` (or the profile/date allow-list). Returns (ok, {'numbers':[], 'tech':[]})
    listing offending tokens. This is the hard accuracy gate.

    `allow_text` widens ONLY the technology allow-list -- pass the job description for
    a cover letter, which may legitimately name the employer's stack (including to
    disclaim a gap honestly). Numbers are never loosened this way, and the CV should
    be verified WITHOUT allow_text so every CV claim traces to master_cv.md."""
    allow_nums = profile_allowlist_numbers(profile or {})
    master_nums = {_norm_num(t) for t in NUM_RE.findall(master)}
    gen_for_nums = DATE_RE.sub(" ", generated)      # don't police date tokens
    gen_nums = {_norm_num(t) for t in NUM_RE.findall(gen_for_nums)}
    bad_nums = sorted(n for n in gen_nums
                      if n and n not in master_nums and n not in allow_nums)

    prof_skills = {s.lower() for s in flatten_skills(profile or {})}
    tech_vocab = load_vocab(profile)["tech"]
    bad_tech = sorted(t for t in tech_vocab
                      if mentions(generated, t) and not mentions(master, t)
                      and t.lower() not in prof_skills
                      and not (allow_text and mentions(allow_text, t)))

    ok = not bad_nums and not bad_tech
    return ok, {"numbers": bad_nums, "tech": bad_tech}


# Section headings an ATS-friendly CV may carry (folded, lowercased).
ATS_ALLOWED_HEADINGS = {
    "skills", "technical skills", "projects", "experience", "work experience",
    "professional experience", "education", "certifications", "certificates",
    "awards", "languages", "contact", "summary", "profile", "publications",
}
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.\w+")
_HTML_RE = re.compile(r"<\s*(table|img|div|span|thead|tbody|tr|td|th|style|script|"
                      r"col|colgroup|figure|iframe|/?html|/?body)\b", re.IGNORECASE)


def ats_lint(cv_text: str) -> list[str]:
    """Return ATS-hygiene violations (empty list = clean). Enforces single-column,
    standard headings, text-based content (no tables/images/HTML), contact in body."""
    v: list[str] = []
    if re.search(r"^\s*\|.*\|", cv_text, re.M) or re.search(r"\|\s*:?-{3,}", cv_text):
        v.append("markdown table detected (ATS parsers mangle tables - use bullet lists)")
    if re.search(r"!\[[^\]]*\]\([^)]*\)", cv_text):
        v.append("image detected (ATS cannot read images - text only)")
    mtag = _HTML_RE.search(cv_text)
    if mtag:
        v.append(f"raw HTML/layout tag <{mtag.group(1)}> (breaks single-column text flow)")
    for line in cv_text.splitlines():
        if line.startswith("## "):
            h = _fold(line[3:].strip())
            if h not in ATS_ALLOWED_HEADINGS:
                v.append(f"non-standard section heading: '{line[3:].strip()}'")
    if not _EMAIL_RE.search(cv_text):
        v.append("no email address found in the body (contact info must be in the text)")
    return v


def check(job_id: int, cv_path: str, db_path: str) -> tuple[float | None, dict]:
    conn = db.connect(db_path)
    db.init_db(conn)
    job = db.get_job(conn, job_id)
    if job is None:
        raise SystemExit(f"no job with id {job_id}")
    desc = job["description"] or ""
    if not desc.strip():
        raise SystemExit(f"job {job_id} has no description to check against")
    if not os.path.exists(cv_path):
        raise SystemExit(f"CV not found: {cv_path} (tailor the job first)")
    cv = open(cv_path, encoding="utf-8").read()

    profile = yaml.safe_load(open(PROFILE_PATH, encoding="utf-8")) or {}
    skills = flatten_skills(profile)
    vocab = load_vocab(profile)
    syn = vocab["synonyms"]

    # skills the posting asks for AND the candidate genuinely has
    # (English or German wording — postings are often German, the profile is not)
    wanted = sorted({s for s in skills if mentions_skill(desc, s, syn)}, key=str.lower)
    covered = [s for s in wanted if mentions_skill(cv, s, syn)]
    missing = [s for s in wanted if s not in covered]

    # hard requirements the posting names that aren't in the profile at all
    prof_lower = {s.lower() for s in skills}
    gaps = sorted({c for c in vocab["common"]
                   if gap_present(desc, c) and c not in prof_lower
                   and not any(c in s.lower() or s.lower() in c for s in skills)},
                  key=str.lower)

    # broad domain terms present when there is no hard-skill overlap to judge on
    domain_hits = sorted({d for d in vocab["signals"] if mentions(desc, d)}, key=str.lower)

    # 1) SELF-COVERAGE: of your matching skills, how many made it onto the CV.
    #    None (not 1.0) when the posting names none of your skills — an empty
    #    intersection is not perfect coverage.
    self_coverage = (len(covered) / len(wanted)) if wanted else None

    # 2) JD-FIT: of the hard skills the JD names, how many you possess.
    jd_hard = sorted(set(wanted) | set(gaps), key=str.lower)
    jd_fit = (len(wanted) / len(jd_hard)) if jd_hard else None

    return self_coverage, {"job": job, "cv": cv, "cv_path": cv_path, "desc": desc,
                           "wanted": wanted, "covered": covered, "missing": missing,
                           "gaps": gaps, "domain_hits": domain_hits,
                           "jd_hard": jd_hard, "jd_fit": jd_fit, "synonyms": syn}


def extract_pdf_text(path: str) -> str | None:
    """Text a parser would pull from the PDF. Tries pdfminer, then the pdftotext
    binary. Returns None if neither is available (feature degrades, never crashes)."""
    try:
        from pdfminer.high_level import extract_text  # type: ignore
        return extract_text(path) or ""
    except Exception:
        pass
    exe = shutil.which("pdftotext")
    if exe:
        import subprocess
        out = subprocess.run([exe, "-q", path, "-"], capture_output=True, text=True)
        if out.returncode == 0:
            return out.stdout
    return None


def _bar(pct: int) -> str:
    return "#" * (pct // 5) + "." * (20 - pct // 5)


def run_coverage(args) -> int:
    cv_path = args.cv or os.path.join(SKILL_ROOT, "applications", str(args.job_id), "cv.md")
    self_coverage, r = check(args.job_id, cv_path, args.db)
    job = r["job"]

    print(f"\nATS check — job {args.job_id}: {job['title']} @ {job['company']}")
    print(f"  CV: {os.path.relpath(cv_path, SKILL_ROOT)}")

    # --- SELF-COVERAGE -------------------------------------------------------
    if self_coverage is None:
        print("\n  self-coverage: undefined — the posting names none of your profile skills.")
        if r["domain_hits"]:
            print("     BUT this reads as an on-domain role — it mentions "
                  + ", ".join(f"'{d}'" for d in r["domain_hits"]) + ".")
            print("     Likely a narrative JD that just doesn't list tool names. Review by")
            print("     eye — do NOT treat this as off-domain.")
        else:
            print("     No domain signals either — likely genuinely off-domain (or the JD")
            print("     is too thin/generic to match). Check the 'posting also asks for' list.")
    else:
        pct = round(self_coverage * 100)
        note = ""
        if len(r["wanted"]) < 3:
            note = f"   [low confidence — only {len(r['wanted'])} skill(s) matched]"
        print(f"\n  self-coverage {pct:>3}%  [{_bar(pct)}]  "
              f"({len(r['covered'])}/{len(r['wanted'])} of your matching skills on the CV){note}")

    # --- JD-FIT --------------------------------------------------------------
    if r["jd_fit"] is not None:
        fpct = round(r["jd_fit"] * 100)
        print(f"  JD-fit        {fpct:>3}%  [{_bar(fpct)}]  "
              f"({len(r['wanted'])}/{len(r['jd_hard'])} hard skills this JD names, you have)")

    if r["covered"]:
        print("\n  on the CV:   " + ", ".join(r["covered"]))
    if r["missing"]:
        print("\n  ** MISSING (you have these — the posting wants them — add to the CV): **")
        print("     " + ", ".join(r["missing"]))
    if r["gaps"]:
        print("\n  posting also asks for (NOT in your profile — do not fabricate, just be aware):")
        print("     " + ", ".join(r["gaps"]))

    # --- PDF PARSEABILITY (optional) ----------------------------------------
    if args.pdf:
        print()
        if not os.path.exists(args.pdf):
            print(f"  --pdf: file not found: {args.pdf}")
        else:
            pdf_text = extract_pdf_text(args.pdf)
            if pdf_text is None:
                print("  --pdf: no PDF text extractor available (install pdfminer.six or "
                      "pdftotext) — skipped.")
            else:
                rel = os.path.relpath(args.pdf, SKILL_ROOT)
                # skills visible in cv.md but lost when the PDF is parsed
                dropped = [s for s in r["covered"]
                           if not mentions_skill(pdf_text, s, r["synonyms"])]
                ratio = len(pdf_text.strip()) / max(len(r["cv"].strip()), 1)
                print(f"  PDF parse check ({rel}):")
                if ratio < 0.3:
                    print(f"     ** PDF text looks incomplete (~{round(ratio*100)}% of the "
                          "markdown's length) — likely a layout/parse problem (columns,")
                    print("        tables, text-as-image). A real ATS may read little of it. **")
                if dropped:
                    print("     ** these skills are on cv.md but MISSING from the parsed PDF: **")
                    print("        " + ", ".join(dropped))
                if not dropped and ratio >= 0.3:
                    print("     OK — every matched skill survives the PDF parse.")
    print()

    # --min gates on SELF-COVERAGE (the under-sell guard SKILL.md checks before TAILORED)
    if args.min is not None:
        if self_coverage is None:
            print("no skill overlap to measure — cannot satisfy the coverage gate",
                  file=sys.stderr)
            return 1
        if self_coverage < args.min:
            print(f"self-coverage {round(self_coverage*100)}% is below the "
                  f"{round(args.min*100)}% gate", file=sys.stderr)
            return 1
    return 0


def run_match(args) -> int:
    profile = yaml.safe_load(open(PROFILE_PATH, encoding="utf-8")) or {}
    conn = db.connect(args.db)
    db.init_db(conn)
    job = db.get_job(conn, args.job_id)
    if job is None:
        raise SystemExit(f"no job with id {args.job_id}")
    if not (job["description"] or "").strip():
        raise SystemExit(f"job {args.job_id} has no description to score against")

    m = score_match(job, profile)
    mcfg = profile.get("matching") or {}
    min_score = args.min if args.min is not None else int(mcfg.get("min_match_score", 65))
    report = build_match_report(job, m, min_score)

    print(f"\nMatch check — job {args.job_id}: {job['title']} @ {job['company']}")
    print(f"  match score: {m['score']}/100   (threshold {min_score})")
    print(f"  must-haves matched: {', '.join(m['must_matched']) or '(none detected)'}")
    if m["must_missing"]:
        print(f"  ** MISSING must-haves: {', '.join(m['must_missing'])} **")
    if m["nice_matched"]:
        print(f"  nice-to-haves matched: {', '.join(m['nice_matched'])}")
    print(f"  location: {m['location']['verdict']}")
    for miss, near in m["adjacent"].items():
        print(f"  adjacent (NOT counted): JD wants {miss}; you have {', '.join(near)}")

    cap = int(mcfg.get("daily_application_cap", 10))
    used = db.count_transitions_today(conn, db.TAILORED)
    print(f"  daily tailor cap: {used}/{cap} used today")

    app_dir = os.path.join(SKILL_ROOT, "applications", str(args.job_id))
    os.makedirs(app_dir, exist_ok=True)
    with open(os.path.join(app_dir, "match_report.md"), "w", encoding="utf-8") as fh:
        fh.write(report)
    db.set_match(conn, args.job_id, m["score"], report)

    if args.dry_run:
        print("  [dry-run] score + Match Report written; status unchanged, nothing gated.")
        return 0
    if m["score"] >= min_score:
        print(f"  -> passes the gate (>= {min_score}).")
    elif job["status"] in (db.NEW, db.RANKED):
        db.set_status(conn, args.job_id, db.SKIPPED_LOW_MATCH,
                      note=f"auto-gated: match {m['score']} < {min_score}")
        print(f"  -> GATED: {m['score']} < {min_score}; queued SKIPPED_LOW_MATCH. "
              f"Read applications/{args.job_id}/match_report.md; override to APPROVED to pursue.")
    else:
        print(f"  -> below threshold ({m['score']} < {min_score}), but status is "
              f"{job['status']} (already past review) - not auto-gating.")
    return 0


def run_verify(args) -> int:
    profile = yaml.safe_load(open(PROFILE_PATH, encoding="utf-8")) or {}
    master = open(MASTER_CV_PATH, encoding="utf-8").read()
    conn = db.connect(args.db)
    db.init_db(conn)
    job = db.get_job(conn, args.job_id)
    jd = (job["description"] if job else "") or ""
    app_dir = os.path.join(SKILL_ROOT, "applications", str(args.job_id))
    # cv.md: verified against master ONLY (allow_text=""), and ATS-linted.
    # cover_letter.md: may also name the employer's stack from the JD (allow_text=jd).
    targets = [(name, os.path.join(app_dir, name), lint, allow)
               for name, lint, allow in (("cv.md", True, ""), ("cover_letter.md", False, jd))
               if os.path.exists(os.path.join(app_dir, name))]
    if not targets:
        raise SystemExit(f"no cv.md/cover_letter.md in {app_dir} (tailor the job first)")

    failed = False
    print(f"\nVerify — job {args.job_id}: accuracy (anti-fabrication) + ATS hygiene")
    for name, path, lint, allow in targets:
        text = open(path, encoding="utf-8").read()
        ok, off = verify_no_fabrication(master, text, profile, allow_text=allow)
        print(f"\n  {name}:")
        if ok:
            print("    accuracy: OK — every number and technology traces to master_cv.md")
        else:
            failed = True
            if off["numbers"]:
                print("    ** FABRICATION - numbers not in master_cv.md: "
                      + ", ".join(off["numbers"]) + " **")
            if off["tech"]:
                print("    ** FABRICATION - technologies not in master_cv.md: "
                      + ", ".join(off["tech"]) + " **")
        if lint:
            violations = ats_lint(text)
            if violations:
                failed = True
                print("    ATS lint FAILED:")
                for x in violations:
                    print(f"      - {x}")
            else:
                print("    ATS lint: OK — single-column, standard headings, contact in body")

    mcfg = profile.get("matching") or {}
    cap = int(mcfg.get("daily_application_cap", 10))
    conn = db.connect(args.db)
    db.init_db(conn)
    used = db.count_transitions_today(conn, db.TAILORED)
    if used >= cap and not args.force:
        failed = True
        print(f"\n  ** daily tailor cap reached ({used}/{cap}) — pass --force to override. **")
    else:
        print(f"\n  daily tailor cap: {used}/{cap} used today")

    if failed:
        print("\n  RESULT: FAIL — do NOT mark this job TAILORED; fix the flagged items first.")
        return 1
    print("\n  RESULT: PASS — accuracy + ATS hygiene clean.")
    return 0


def main(argv: list[str]) -> int:
    # Back-compat: `ats_check.py 860 [--cv ..] [--pdf ..] [--min ..]` still runs coverage.
    if argv and argv[0].lstrip("-").isdigit():
        argv = ["coverage"] + argv

    ap = argparse.ArgumentParser(description="job-fetcher match + ATS + anti-fabrication gate")
    ap.add_argument("--db", default=db.DEFAULT_DB_PATH)
    sub = ap.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("coverage", help="keyword self-coverage + JD-fit (the original check)")
    pc.add_argument("job_id", type=int)
    pc.add_argument("--cv", help="path to tailored cv.md (default applications/<id>/cv.md)")
    pc.add_argument("--pdf", help="also check the rendered PDF's parsed text")
    pc.add_argument("--min", type=float, default=None,
                    help="fail (exit 1) if self-coverage falls below this fraction, e.g. 0.7")

    pm = sub.add_parser("match", help="deterministic match score + Match Report + gate")
    pm.add_argument("job_id", type=int)
    pm.add_argument("--min", type=int, default=None, help="override min_match_score")
    pm.add_argument("--dry-run", action="store_true",
                    help="write score + Match Report, change no status, gate nothing")

    pv = sub.add_parser("verify", help="anti-fabrication + ATS lint on the tailored files")
    pv.add_argument("job_id", type=int)
    pv.add_argument("--force", action="store_true", help="override the daily tailor cap")

    args = ap.parse_args(argv)
    if args.cmd == "coverage":
        return run_coverage(args)
    if args.cmd == "match":
        return run_match(args)
    if args.cmd == "verify":
        return run_verify(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
