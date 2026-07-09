---
name: job-fetcher
description: >-
  Runs the user's END-TO-END job-search loop — fetch → rank → review → tailor →
  apply → track — for a Werkstudent / early-career data-science & AI candidate in
  Germany. USE THIS SKILL PROACTIVELY, do not just answer in prose, whenever the
  user says anything like "find jobs", "find me a job", "job search", "search for
  jobs", "any new jobs", "fetch jobs", "data science jobs", "AI jobs",
  "werkstudent", "working student", "internship", "Praktikum", "Bewerbung",
  "rank these jobs", "shortlist", "which jobs should I apply to", "tailor my CV",
  "tailor my resume", "tailor a cover letter", "apply to this", or asks about the
  status / outcomes of their applications. Claude ITSELF is the ranking and
  tailoring model: it scores each job for fit and writes a tailored CV + cover
  letter in-context, grounded ONLY in the user's real profile under
  assets/profile/ — never fabricating experience the user lacks. Deterministic
  steps (fetching from the Bundesagentur für Arbeit API, dedup, SQLite storage,
  status tracking) run via scripts/. The loop is human-in-the-loop and resumable
  via SQLite: it PAUSES for the user to approve the shortlist and to apply
  manually before advancing to the next job.
---

# job-fetcher

A human-in-the-loop job-search assistant for a Werkstudent / early-career
data-science & AI candidate in Germany. **You (Claude) are the model** — you do
the judgment work (fit scoring, CV/cover-letter tailoring) directly in-context by
reading this file and the profile. The Python scripts only do deterministic work:
fetching, dedup, SQLite storage, and status tracking. Never call an external LLM
API.

## Files

- `search_config.yaml` — **the single place** that defines what gets fetched:
  `roles`, `locations`, `sources` (bundesagentur · arbeitnow · jsearch), and
  fetch tuning (radius, recency). Edit this to retarget the search; `fetch.py`
  reads it. The `jsearch` source (LinkedIn/Indeed) needs `JSEARCH_API_KEY` in a
  local `.env` (auto-loaded) and skips itself if unset — mind its small free quota.
- `assets/profile/profile.yaml` — who the candidate is: skills, strengths, and
  **constraints** (German A1, Werkstudent 20h cap, early-career). Drives your
  ranking. Read it, don't regenerate it.
- `assets/profile/master_cv.md` — the full CV. Tailoring rewrites **from** this;
  never invent content not traceable to it.
- `scripts/db.py` — SQLite schema + status state machine (single source of truth).
- `scripts/fetch.py` — Bundesagentur für Arbeit Jobsuche API → normalize → dedup → insert.
- `scripts/track.py` — record application outcomes.
- `scripts/md2pdf.py` — convert a tailored `.md` to a styled PDF (Chrome/Edge headless; no extra deps).
- `references/german_cv.md` — German-market CV + cover-letter conventions.

State lives in `state/jobs.db`. Status lifecycle:
`NEW → RANKED → APPROVED → TAILORED → APPLIED → RESPONSE/REJECTED/GHOSTED`
(plus `SKIPPED` when the user rejects a job at review).

## Interaction style — be concise, not chatty

This skill runs a lot of mechanical steps. Keep the conversation tight:

- **Don't narrate plumbing.** No "Let me read the file / run a command" play-by-play.
  Just do it and report the *result*.
- **At each PAUSE, ask exactly ONE question** with a clear default — e.g.
  "Approve which ids? (default: 66)". Do **not** present a 3–4 option menu every
  turn, and don't offer optional extras (PDFs, German versions, re-fetching)
  unprompted — do the core task and, at most, name one relevant next step.
- **Surface only decision-relevant caveats** — 1–3 bullets max (e.g. a genuine
  blocker like German level, a location problem). Don't list every consideration.
- **Don't re-summarize.** Say each thing once. No recap walls.
- The PAUSES themselves are non-negotiable (see steps 3 and 5) — being concise
  means shorter messages, not skipping the human-in-the-loop checkpoints.

## The 6-step workflow

Run these in order. **Respect the two PAUSE points** — do not steamroll past the
user.

### 1. FETCH  *(script)*
Run `python scripts/fetch.py` (it reads `roles`/`locations`/`sources` from
`search_config.yaml`, dedups across sources, and inserts NEW jobs). Report how
many new jobs landed, per source. To retarget the search, edit
`search_config.yaml` — no code changes.

### 2. RANK  *(you, in-context)*

Pull every job still in `NEW` (`python scripts/db.py list NEW`, then read each
with `db.py show <id>` — the `description` field is what you score against). Read
`profile.yaml` `skills`, `strengths`, and especially `constraints`. Score each
job **0–100** and give **2–4 short reasons**.

**Scoring rubric — additive, then apply caps.**

Start at 0 and add:

| Component | Points | How to award |
|---|---|---|
| **Domain match** | 0–40 | Does the *actual work* (title + description) match a target_role: data science, ML, AI/LLM, data engineering, computer vision, NLP, analytics? Full 40 = squarely one of these; ~20 = data-adjacent (BI/reporting); 0 = unrelated (sales, HR, office, generic admin) even if the title says "Werkstudent". |
| **Skills overlap** | 0–25 | Count distinct `profile.yaml` skills (Python, scikit-learn, PyTorch, SQL, Spark, LangChain, RAG, YOLO, Docker, pandas…) that appear in the description. ~5 pts per solid hit, capped at 25. |
| **Employment-type fit** | 0–20 | Werkstudent / working-student / intern / part-time (Teilzeit) = 20. Explicit full-time permanent (Vollzeit / Festanstellung) with no student option = 5. Unstated = 12. |
| **Seniority fit** | 0–10 | Entry / junior / student / "keine Erfahrung nötig" = 10. Mid unstated = 6. Senior / Lead / Principal / Head / Manager, or "5+ Jahre Berufserfahrung" = 0. |
| **Language & location fit** | 0–5 | English-friendly or English working language, and reachable (target location or genuine remote/homeoffice) = 5. German-only with no English = 1. |

**Then apply caps** (take the *lowest* applicable cap — these encode the profile
`constraints`; a job can score high on paper yet still be a poor real-world fit):

- Unrelated domain (no data/AI/ML content at all) → **cap 25**.
- Full-time permanent with **no** Werkstudent/intern/part-time option → **cap 45**
  (candidate is limited to ~20h/week during semester).
- Clearly senior (Lead/Head/Senior/Principal/Manager or heavy experience demand)
  → **cap 35**.
- Requires German **above the candidate's level** → **cap 40**. If the profile
  `german_level` is A1/A2, this includes not just "fluent"/C1/C2/"verhandlungssicher"/
  "fließend"/"sehr gute Deutschkenntnisse" but also plain **"gute Deutschkenntnisse"**
  and any German-only posting where the *work itself* is German-language. Only a
  stated "Grundkenntnisse"/"basic German" or an explicitly English-working-language
  role escapes this cap.

**Bands** (for your recommendation, not stored separately):
`80–100` strong — recommend · `60–79` good — worth applying · `40–59`
borderline · `0–39` poor — suggest skipping.

**Store each result** — this advances `NEW → RANKED`:

```bash
python - <<'PY'
import sys; sys.path.insert(0,"scripts"); import db
c = db.connect()
db.set_score(c, JOB_ID, SCORE, "reason 1; reason 2; reason 3")
PY
```

Reasons must be concrete and name the **matched skills**, the **main gap**, and
the **seniority / employment-type / visa / language** verdict — e.g.
*"Strong ML match (Python, scikit-learn, PyTorch); but full-time permanent, not
Werkstudent (hours conflict); German-language posting (A1 gap)."*

### 3. REVIEW  *(you → user, then **PAUSE**)*

Show a shortlist of all `RANKED` jobs **sorted by score descending** as a table:

```
#  Score  Title                                 Company              Location    Type         Why (one line)
```

Include the job `id`, score, and a one-line reason (matched skills + main gap).
Put a visual divider under score 60 so the user sees which you'd actually
recommend. Then ask the user to **approve or reject by id** (e.g. "approve 6, 10;
skip the rest").

Apply their decisions:

```bash
python scripts/db.py set-status <id> APPROVED   # user wants to pursue it
python scripts/db.py set-status <id> SKIPPED    # user rejects it
```

**Then STOP.** Do not tailor anything until the user has given their approvals.
This is a hard pause point.

### 4. TAILOR  *(you, in-context, ONE JOB AT A TIME)*

Work the `APPROVED` queue **one job at a time, highest score first**
(`python scripts/db.py list APPROVED`). For the single job you pick:

1. Read the posting (`python scripts/db.py show <id>` — use the `description`),
   `assets/profile/master_cv.md`, and `references/german_cv.md` for conventions.
2. Write two files into `applications/<id>/`:
   - `cv.md` — the tailored CV
   - `cover_letter.md` — the cover letter

   Each file must be **plain, clean markdown — the file IS the finished
   document**. Never write tool-call scaffolding, XML/HTML tags (`</content>`,
   `</invoke>`, `</output>`), or a code-fence wrapper around the whole file. After
   writing, sanity-check that the last line is real CV/letter content, not a tag.

**Tailoring the CV** — you are *reordering, selecting, and rephrasing* from
`master_cv.md`, never inventing:
- Lead with a 2–3 line summary rewritten to mirror this role's language.
- Put the **2–4 most relevant projects first**; drop projects irrelevant to this
  posting. (For an LLM/AI role → AI-CEO, University AI Copilot, RADE; for CV →
  Grain-Gain, Annotator; for data engineering → ETL/ELT, F1.)
- Reorder the skills so the posting's required skills that the candidate
  **genuinely has** appear first. Mirror the posting's exact keywords **only when
  they are true** (ATS matching), e.g. write "scikit-learn" if the posting says
  scikit-learn and the candidate lists it.
- Keep Education and Certifications intact.
- **ATS-friendly formatting:** plain markdown headings, normal bullet lists, no
  tables, no columns, no images, standard section names (Summary, Skills,
  Experience/Projects, Education, Certifications). One–two pages.
- **Never fabricate.** If the posting wants a skill the candidate lacks, do not
  claim it — foreground the closest *real* strength instead. If a must-have is
  genuinely missing, tell the user in your summary rather than papering over it.

**Cover letter** — short (≈180–250 words, one page), specific to *this* company
and role: name the company, connect 1–2 real projects to what they do, state
Werkstudent/availability and English C2 / German A1 honestly. Follow
`references/german_cv.md` for German-market norms (contact block, date/place
line, formal greeting/closing). Default to **English**; if the posting explicitly
requires German, still draft in English and **flag** that a German version is
needed — do not machine-write fluent German the candidate can't back up.

3. Mark it tailored: `python scripts/db.py set-status <id> TAILORED`.

**Optional — export PDFs.** If the user wants PDFs (many portals require them),
convert each file. Write body paragraphs as single lines in the `.md` so they
flow to full width; the letterhead/education lines stay on separate lines.

```bash
python scripts/md2pdf.py applications/<id>/cv.md           applications/<id>/cv.pdf
python scripts/md2pdf.py applications/<id>/cover_letter.md applications/<id>/cover_letter.pdf
```

For a German-market employer, also offer a German version (`cv_de.md`,
`cover_letter_de.md`) following `references/german_cv.md` — but only draft German
if the user asks; keep the honest A1 caveat.

### 5. APPLY  *(user, then **PAUSE**)*

Present a short summary of what you changed and the two file paths
(`applications/<id>/cv.md`, `applications/<id>/cover_letter.md`), plus the job
URL. Note any missing must-haves you found. **Then STOP and wait.** The user
applies manually. Do **not** tailor the next `APPROVED` job until the user
confirms they've applied (or asks for edits). This is a hard pause point — the
loop is resumable, so it is always safe to stop here.

### 6. TRACK  *(script)*

When the user reports back, record it with `scripts/track.py`:

```bash
python scripts/track.py applied  <id> --note "applied via <where>"   # TAILORED -> APPLIED
python scripts/track.py response <id> --note "recruiter call"        # APPLIED  -> RESPONSE
python scripts/track.py rejected <id>                                # APPLIED  -> REJECTED
python scripts/track.py ghosted  <id>                                # APPLIED  -> GHOSTED
python scripts/track.py note     <id> "any free-form note"
python scripts/track.py board                                        # show the pipeline
```

After recording, **return to step 4** for the next `APPROVED` job. Repeat until
the `APPROVED` queue is empty, then offer to FETCH again. Because all state is in
`state/jobs.db`, you can resume any time: `APPROVED` = queued to tailor,
`TAILORED` = written and waiting to apply, `APPLIED` = waiting on an outcome.

## Guardrails

- **Never fabricate** skills, employers, dates, or achievements. Everything in a
  tailored CV must trace to `master_cv.md`.
- **Honor constraints** from profile.yaml when ranking: German-fluency-required
  or full-time-senior roles are poor fits and must be down-ranked.
- **One job at a time** through tailor/apply. The loop is resumable via SQLite —
  you can stop and pick up where the statuses left off.
