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
  • German postings are matched too. profile.yaml is English but most postings are
    not, so SKILL_SYNONYMS maps skills to common German wordings, umlauts/eszett are
    folded automatically (ä→ae, ß→ss …), and DOMAIN_SIGNALS catches narrative German
    JDs that describe the domain ("Datenanalysen", "Künstliche Intelligenz") without
    listing hard-skill tokens.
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
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys

import yaml

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import db  # noqa: E402

SKILL_ROOT = os.path.dirname(SCRIPT_DIR)
PROFILE_PATH = os.path.join(SKILL_ROOT, "assets", "profile", "profile.yaml")

# Common data/AI stack terms used to surface hard requirements the posting names.
# Any of these NOT in the candidate's profile becomes a "posting also asks for"
# gap (informational — never added to the CV).
COMMON_SKILLS = {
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
# narrative prose that simply never lists tool names.
DOMAIN_SIGNALS = {
    "data science", "data analytics", "data analysis", "machine learning",
    "artificial intelligence", "analytics", "statistics", "data mining",
    "datenanalyse", "datenanalysen", "datenauswertung", "datengetrieben",
    "kuenstliche intelligenz", "maschinelles lernen", "statistik",
    "datenwissenschaft", "big data", "business intelligence",
}

# German (and common variant) wordings for skills the candidate genuinely has.
# Umlauts/eszett are folded by _fold(), so ascii spellings here match both forms.
SKILL_SYNONYMS: dict[str, tuple[str, ...]] = {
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


def _fold(s: str) -> str:
    """Lowercase and fold German umlauts/eszett to ascii so 'Ausreißer' and
    'ausreisser' (and umlaut vs. plain vowels) match the same."""
    s = s.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return s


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


def synonyms_for(skill: str) -> tuple[str, ...]:
    """German/variant wordings for a profile skill, matched by substring so
    'Retrieval-Augmented Generation (RAG)' picks up the 'rag' entry."""
    s = skill.lower()
    out: list[str] = []
    for key, alts in SKILL_SYNONYMS.items():
        if key in s or s in key:
            out.extend(alts)
    return tuple(dict.fromkeys(out))


def mentions_skill(text: str, skill: str) -> bool:
    """True if the text names this skill in English or a known German wording."""
    if mentions(text, skill):
        return True
    return any(mentions(text, alt) for alt in synonyms_for(skill))


def gap_present(desc: str, term: str) -> bool:
    """Does the posting name this COMMON_SKILLS term? Ambiguous short tokens go
    through the stricter case-sensitive surface-form check."""
    if term in AMBIGUOUS_SHORT:
        return short_token_present(desc, term)
    return mentions(desc, term)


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

    # skills the posting asks for AND the candidate genuinely has
    # (English or German wording — postings are often German, the profile is not)
    wanted = sorted({s for s in skills if mentions_skill(desc, s)}, key=str.lower)
    covered = [s for s in wanted if mentions_skill(cv, s)]
    missing = [s for s in wanted if s not in covered]

    # hard requirements the posting names that aren't in the profile at all
    prof_lower = {s.lower() for s in skills}
    gaps = sorted({c for c in COMMON_SKILLS
                   if gap_present(desc, c) and c not in prof_lower
                   and not any(c in s.lower() or s.lower() in c for s in skills)},
                  key=str.lower)

    # broad domain terms present when there is no hard-skill overlap to judge on
    domain_hits = sorted({d for d in DOMAIN_SIGNALS if mentions(desc, d)}, key=str.lower)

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
                           "jd_hard": jd_hard, "jd_fit": jd_fit}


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


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="ATS keyword check (self-coverage + JD-fit)")
    ap.add_argument("job_id", type=int)
    ap.add_argument("--cv", help="path to tailored cv.md (default applications/<id>/cv.md)")
    ap.add_argument("--pdf", help="also check the rendered PDF's parsed text")
    ap.add_argument("--db", default=db.DEFAULT_DB_PATH)
    ap.add_argument("--min", type=float, default=None,
                    help="fail (exit 1) if self-coverage falls below this fraction, e.g. 0.7")
    args = ap.parse_args(argv)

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
                dropped = [s for s in r["covered"] if not mentions_skill(pdf_text, s)]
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


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
