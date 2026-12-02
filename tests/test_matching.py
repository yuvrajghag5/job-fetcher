#!/usr/bin/env python3
"""Tests for the job-fetcher accuracy + targeting overhaul.

Covers the acceptance criteria:
  1. A JD demanding FastAPI/Next.js/Postgres/TS -> those listed MISSING, score < gate.
  2. verify_no_fabrication catches altered numbers/tech (7-stage, 2,455-row cases)
     and passes a faithful CV.
  3. score_match never credits an adjacent-but-different skill (Flask != FastAPI).
  4. A well-matched remote / Heidelberg-area role scores high and passes the gate.
  + location_fit, ats_lint, and the SKIPPED_LOW_MATCH status machine.
  + profile-driven field vocabulary (load_vocab): a non-data profile (mechanical
    engineering) gets its own gaps/adjacency/fabrication checks, data/AI terms
    don't leak in, old profiles fall back to the built-in lists, and
    matching.city_coords extends the commute table.

Run:  python tests/test_matching.py
"""
import os
import sys
import unittest

SCRIPT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPT_DIR)

import ats_check as ac  # noqa: E402
import db  # noqa: E402

# A minimal, hermetic profile (does not touch the real profile.yaml).
PROFILE = {
    "contact": {"city": "Mannheim", "phone": "0170 0000000"},
    "matching": {
        "min_match_score": 65, "daily_application_cap": 10,
        "base_location": "Mannheim", "commute_radius_km": 50,
        "remote_only": False, "relocation": False,
    },
    "skills": {
        "backend": ["Python", "Flask", "REST APIs", "SQL", "MySQL", "Docker", "Linux", "Git"],
        "ml": ["scikit-learn", "PyTorch", "pandas"],
        "llm": ["LangChain", "RAG", "ChromaDB"],
        "web": ["JavaScript"],
    },
}

# A JD whose MUST-HAVE section demands a stack the candidate does NOT have.
JD_WRONG_STACK = {
    "id": 1, "title": "Senior Full Stack Engineer", "company": "Acme",
    "location": "remote", "status": db.NEW,
    "description": """About the role. We build things.

MUST-HAVE
- FastAPI backend services
- Next.js frontend
- PostgreSQL database and schema migrations
- TypeScript everywhere

NICE-TO-HAVE
- Docker

WHAT WE OFFER
- snacks and a laptop
""",
}

# A JD that matches the candidate well, in commuting range.
JD_GOOD = {
    "id": 2, "title": "Working Student Data Science", "company": "GoodCo",
    "location": "Heidelberg", "status": db.NEW,
    "description": """We are a data team.

Requirements
- Python
- SQL
- pandas
- scikit-learn
- Docker

Nice-to-have
- LangChain

What we offer
- flexible hours
""",
}


class TestScoreMatch(unittest.TestCase):
    def test_wrong_stack_lists_missing_and_scores_low(self):
        """AC1: FastAPI/Next.js/Postgres/TS are MISSING and the score is below gate."""
        m = ac.score_match(JD_WRONG_STACK, PROFILE)
        for want in ("fastapi", "next.js", "postgresql", "typescript"):
            self.assertIn(want, m["must_missing"], f"{want} should be a missing must-have")
        self.assertEqual(m["must_matched"], [], "candidate has none of the must-haves")
        self.assertLess(m["score"], 65, f"score {m['score']} should be below the gate")

    def test_no_adjacent_credit(self):
        """AC3: Flask != FastAPI, MySQL != PostgreSQL, JS != TS -- surfaced, not counted."""
        m = ac.score_match(JD_WRONG_STACK, PROFILE)
        self.assertEqual(m["must_frac"], 0.0)
        self.assertIn("fastapi", m["adjacent"])
        self.assertIn("flask", m["adjacent"]["fastapi"])
        self.assertIn("postgresql", m["adjacent"])
        self.assertIn("typescript", m["adjacent"])

    def test_good_role_scores_high_and_passes(self):
        """AC4: a well-matched remote/Heidelberg-area role scores high and passes."""
        m = ac.score_match(JD_GOOD, PROFILE)
        self.assertEqual(m["must_missing"], [], "candidate has every must-have")
        self.assertGreaterEqual(m["score"], 65)
        self.assertEqual(m["location"]["hard_fail"], False)


class TestLocationFit(unittest.TestCase):
    def test_heidelberg_within_radius(self):
        loc = ac.location_fit(JD_GOOD, PROFILE)
        self.assertEqual(loc["fit"], 1.0)
        self.assertLess(loc["distance_km"], 50)

    def test_far_onsite_hard_fails(self):
        job = {"id": 3, "title": "x", "company": "y", "location": "München",
               "description": "on-site in our Munich office", "status": db.NEW}
        loc = ac.location_fit(job, PROFILE)
        self.assertTrue(loc["hard_fail"])
        self.assertGreater(loc["distance_km"], 200)

    def test_remote_passes(self):
        job = {"id": 4, "title": "x", "company": "y", "location": "Munich",
               "description": "This role is fully remote / remote-friendly.", "status": db.NEW}
        loc = ac.location_fit(job, PROFILE)
        self.assertEqual(loc["fit"], 1.0)

    def test_far_onsite_caps_score(self):
        job = dict(JD_GOOD, location="München",
                   description=JD_GOOD["description"].replace("data team", "on-site Munich team"))
        m = ac.score_match(job, PROFILE)
        self.assertLessEqual(m["score"], 50, "a hard location fail must cap the score")


# The fabrication fixtures the user reported: 7-stage and 2,455-row must be preserved.
MASTER = (
    "AI-CEO: built a 7-stage LLM pipeline. "
    "RADE: trained on a cleaned dataset of 2,455 payloads with pandas and scikit-learn. "
    "University AI Copilot: an ongoing multi-agent platform. "
    "Grade 1.4. Tools: Python, Flask, Docker, LangChain."
)


class TestVerifyNoFabrication(unittest.TestCase):
    def test_altered_stage_count_is_caught(self):
        ok, off = ac.verify_no_fabrication(MASTER, "Built an 8-stage LLM pipeline.", PROFILE)
        self.assertFalse(ok)
        self.assertIn("8", off["numbers"])

    def test_altered_row_count_is_caught(self):
        ok, off = ac.verify_no_fabrication(MASTER, "Trained on 455 payloads.", PROFILE)
        self.assertFalse(ok)
        self.assertIn("455", off["numbers"])

    def test_invented_year_is_caught(self):
        # master gives the Copilot no year; a fabricated 2027 must be flagged
        ok, off = ac.verify_no_fabrication(MASTER, "University AI Copilot (2027).", PROFILE)
        self.assertFalse(ok)
        self.assertIn("2027", off["numbers"])

    def test_invented_technology_is_caught(self):
        ok, off = ac.verify_no_fabrication(MASTER, "Built the backend with FastAPI.", PROFILE)
        self.assertFalse(ok)
        self.assertIn("fastapi", off["tech"])

    def test_faithful_text_passes(self):
        good = ("Built a 7-stage LLM pipeline on 2,455 rows with Python, Docker and "
                "LangChain. Grade 1.4.")
        ok, off = ac.verify_no_fabrication(MASTER, good, PROFILE)
        self.assertTrue(ok, f"faithful text should pass, got {off}")

    def test_profile_numbers_are_allowlisted(self):
        # the phone number is not in the master CV but is legitimate profile data
        ok, off = ac.verify_no_fabrication(MASTER, "Reach me on 0170 0000000.", PROFILE)
        self.assertTrue(ok, f"profile-sourced numbers must be allow-listed, got {off}")

    def test_letter_date_is_not_flagged(self):
        ok, off = ac.verify_no_fabrication(MASTER, "Mannheim, 08.08.2026", PROFILE)
        self.assertTrue(ok, f"a date token must be ignored, got {off}")


class TestAtsLint(unittest.TestCase):
    CLEAN = ("# Jane Doe\n\nData Scientist\n\nMannheim · jane@example.com · 0176 123\n\n"
             "## Skills\n- Python\n\n## Projects\n### A\n- did x\n\n## Education\n**Uni**\n")

    def test_clean_cv_passes(self):
        self.assertEqual(ac.ats_lint(self.CLEAN), [])

    def test_table_is_flagged(self):
        bad = self.CLEAN + "\n| a | b |\n| --- | --- |\n"
        self.assertTrue(any("table" in v for v in ac.ats_lint(bad)))

    def test_nonstandard_heading_is_flagged(self):
        bad = self.CLEAN + "\n## Random Nonsense\n- y\n"
        self.assertTrue(any("non-standard section heading" in v for v in ac.ats_lint(bad)))

    def test_missing_contact_is_flagged(self):
        bad = self.CLEAN.replace("jane@example.com", "jane at example dot com")
        self.assertTrue(any("email" in v for v in ac.ats_lint(bad)))


# A non-data candidate: the field vocabulary comes from the profile, not built-ins.
PROFILE_ME = {
    "contact": {"location": "Graz, Austria"},
    "matching": {
        "min_match_score": 65, "base_location": "Graz", "commute_radius_km": 50,
        "remote_only": False, "relocation": False,
        "city_coords": {"Graz": [47.07, 15.44]},
    },
    "skills": {"cad": ["SolidWorks", "FMEA", "GD&T"]},
    "domain": {
        "field_skills": ["solidworks", "catia", "ansys", "fmea", "gd&t"],
        "signals": ["konstruktion", "maschinenbau"],
        "synonyms": {"solidworks": ["rechnergestützte Konstruktion"]},
        "adjacent": {"catia": ["solidworks"]},
        "include_builtin_vocab": False,
    },
}

JD_ME = {
    "id": 5, "title": "Werkstudent Konstruktion", "company": "MechCo",
    "location": "Graz", "status": db.NEW,
    "description": """Wir suchen Verstaerkung.

Requirements
- SolidWorks
- CATIA
- FMEA
- Python

Nice-to-have
- ANSYS

What we offer
- coffee
""",
}


class TestProfileVocab(unittest.TestCase):
    def test_no_domain_section_uses_builtin(self):
        v = ac.load_vocab(PROFILE)
        self.assertEqual(v["common"], ac.BUILTIN_COMMON_SKILLS)
        self.assertIn("fastapi", v["adjacent"])

    def test_empty_domain_lists_fall_back_to_builtin(self):
        v = ac.load_vocab({"domain": {"field_skills": [], "signals": []}})
        self.assertEqual(v["common"], ac.BUILTIN_COMMON_SKILLS)

    def test_own_domain_replaces_builtin(self):
        v = ac.load_vocab(PROFILE_ME)
        self.assertIn("catia", v["common"])
        self.assertNotIn("python", v["common"], "data/AI terms must not leak in")
        self.assertNotIn("machine learning", v["signals"])

    def test_include_builtin_merges(self):
        prof = {"domain": dict(PROFILE_ME["domain"], include_builtin_vocab=True)}
        v = ac.load_vocab(prof)
        self.assertIn("catia", v["common"])
        self.assertIn("python", v["common"])

    def test_field_gaps_and_adjacency(self):
        m = ac.score_match(JD_ME, PROFILE_ME)
        self.assertEqual(m["must_matched"], ["FMEA", "SolidWorks"])
        self.assertEqual(m["must_missing"], ["catia"],
                         "only field terms count as gaps - Python is not this field's vocab")
        self.assertEqual(m["nice_missing"], ["ansys"])
        self.assertEqual(m["adjacent"], {"catia": ["solidworks"]})

    def test_german_synonym_of_own_skill(self):
        syn = ac.load_vocab(PROFILE_ME)["synonyms"]
        self.assertTrue(ac.mentions_skill("Erfahrung in rechnergestützte Konstruktion",
                                          "SolidWorks", syn))

    def test_field_fabrication_is_caught(self):
        master = "Designed brackets in SolidWorks and ran an FMEA. Grade 1.7."
        ok, off = ac.verify_no_fabrication(master, "Simulated loads in ANSYS.", PROFILE_ME)
        self.assertFalse(ok)
        self.assertIn("ansys", off["tech"])
        # built-in tech names stay policed for non-tech profiles too
        ok, off = ac.verify_no_fabrication(master, "Automated it with Python.", PROFILE_ME)
        self.assertIn("python", off["tech"])
        # ...but ambiguous short words in prose are not
        ok, off = ac.verify_no_fabrication(master, "Ready to go in SolidWorks.", PROFILE_ME)
        self.assertTrue(ok, f"plain prose must pass, got {off}")

    def test_profile_city_coords_extend_table(self):
        loc = ac.location_fit(JD_ME, PROFILE_ME)
        self.assertEqual(loc["distance_km"], 0)
        self.assertEqual(loc["fit"], 1.0)
        no_coords = dict(PROFILE_ME, matching=dict(PROFILE_ME["matching"], city_coords={}))
        self.assertIn("not recognized", ac.location_fit(JD_ME, no_coords)["verdict"])


class TestStatusMachine(unittest.TestCase):
    def test_low_match_transitions(self):
        self.assertIn(db.SKIPPED_LOW_MATCH, db.VALID_TRANSITIONS[db.NEW])
        self.assertIn(db.SKIPPED_LOW_MATCH, db.VALID_TRANSITIONS[db.RANKED])
        # the user can still override a low-match gate up to APPROVED
        self.assertIn(db.APPROVED, db.VALID_TRANSITIONS[db.SKIPPED_LOW_MATCH])


if __name__ == "__main__":
    unittest.main(verbosity=2)
