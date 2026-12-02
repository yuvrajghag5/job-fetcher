---
name: job-fetcher
description: >-
  Runs the user's END-TO-END job-search loop — onboard → fetch → rank → review →
  tailor → apply → track — for a student / early-career candidate in Germany, in
  ANY field: the roles searched for, the ranking and the keyword checks are all
  derived from the user's own CV and answers at onboarding, never from a fixed
  field. USE THIS SKILL PROACTIVELY, do not just answer in prose, whenever the
  user says anything like "find jobs", "find me a job", "job search", "search for
  jobs", "any new jobs", "fetch jobs", "<field> jobs", "set up my job search",
  "here is my CV/resume", "werkstudent", "working student", "internship",
  "Praktikum", "Bewerbung", "rank these jobs", "shortlist", "which jobs should I
  apply to", "tailor my CV", "tailor my resume", "tailor a cover letter", "apply
  to this", or asks about the status / outcomes of their applications. On first
  use (no profile yet) it starts with ONBOARDING (step 0). ALSO use it whenever the user PASTES a
  job description (e.g. copied from LinkedIn, StepStone, Indeed or Xing) — those
  portals cannot be fetched automatically, so the user supplies the JD and it
  enters the same pipeline via scripts/add_job.py (see step 1b). Claude ITSELF is
  the ranking and tailoring model: it scores each job for fit and writes a tailored
  CV + cover letter in-context, grounded ONLY in the user's real profile under
  assets/profile/ — never fabricating experience the user lacks. Deterministic
  steps (fetching from the Bundesagentur für Arbeit API, manual JD intake, dedup,
  SQLite storage, status tracking) run via scripts/. The loop is human-in-the-loop and resumable
  via SQLite: it PAUSES for the user to approve the shortlist and to apply
  manually before advancing to the next job.
---

# job-fetcher

A human-in-the-loop job-search assistant for a student / early-career candidate
in Germany, in **any field**. Nothing in this workflow assumes a field: *what*
gets searched for, *how* jobs are ranked and *which* keywords are checked all come
from the user's own CV and answers, captured once at **onboarding (step 0)** into
`profile.yaml`, `master_cv.md` and `search_config.yaml`. **You (Claude) are the
model** — you do the judgment work (onboarding, fit scoring, CV/cover-letter
tailoring) directly in-context by reading this file and the profile. The Python
scripts only do deterministic work: fetching, dedup, SQLite storage, and status
tracking. Never call an external LLM API.

## Files

- `search_config.yaml` — **the single place** that defines what gets fetched
  (written at onboarding from `search_config.example.yaml`; git-ignored):
  `roles` (derived from the user's background), `locations`, `sources`
  (bundesagentur · arbeitnow · jsearch · adzuna), and fetch tuning (radius,
  recency). Edit this to retarget the search; `fetch.py` reads it. The `jsearch`
  source (LinkedIn/Indeed) needs `JSEARCH_API_KEY` in a local `.env` (auto-loaded)
  and skips itself if unset — mind its small free quota.
- `assets/profile/profile.yaml` — who the candidate is (written at onboarding):
  `background` (field of study, degree, experience areas), `targets` (fields and
  role titles they want, adjacent fields, roles to avoid), `skills`, `strengths`,
  **`constraints`** (language levels, employment type, seniority, hours) and
  `domain` (their field's keyword vocabulary for `ats_check.py`). Drives your
  ranking. Read it; only regenerate it in step 0.
- `assets/profile/master_cv.md` — the full CV (built at onboarding from the CV the
  user supplies). Tailoring rewrites **from** this; never invent content not
  traceable to it.
- `scripts/db.py` — SQLite schema + status state machine (single source of truth).
  Also does two-level dedup (exact + source-independent fingerprint) and job expiry.
- `scripts/fetch.py` — multi-source fetch → normalize → dedup → insert, with retry/
  backoff. Sources: bundesagentur, arbeitnow (free) · jsearch, adzuna (env-keyed).
- `scripts/add_job.py` — **manual intake**: add a job from a job description the user
  pastes (LinkedIn · StepStone · Indeed · Xing). Those portals cannot be fetched, so
  the user supplies the JD and the job joins the normal pipeline. See step 1b.
- `scripts/insights.py` — pipeline health: funnel, stall detector, score
  distribution, staleness, source ROI, outcome rates. Run it to see where the loop is.
- `scripts/ats_check.py` — keyword check, two honest numbers: **self-coverage** (do
  the candidate's real skills that the posting asks for actually appear on the tailored
  `cv.md`? — the under-sell guard) and **JD-fit** (of the hard skills the posting names,
  how many the candidate has). Never invents skills. Folds German umlauts, recognises
  on-domain narrative German JDs (won't call them "off-domain"), flags low-confidence
  scores built on 1–2 keywords, and with `--pdf <path>` checks the rendered PDF's parsed
  text so skills a fancy layout silently drops are caught. It also carries the two
  deterministic gates (folded in here, not separate scripts): **`match <id>`** =
  `score_match` (exact must-have/nice-to-have overlap + location fit → `match_score`,
  Match Report, and auto-gate to `SKIPPED_LOW_MATCH` below `min_match_score`); and
  **`verify <id>`** = `verify_no_fabrication` + ATS lint (every number/date/tech in the
  tailored files must trace to `master_cv.md`; hard gate before `TAILORED`).
- `scripts/track.py` — record application outcomes.
- `scripts/dashboard.py` — generate the applications dashboard from the tracker into
  `state/dashboard.html` by filling `references/dashboard_template.html`. Rerun to
  refresh; publish the HTML as an Artifact. Never hand-write a dashboard.
- `scripts/md2pdf.py` — convert a tailored `.md` to a styled PDF (Chrome/Edge headless; no extra deps).
- `references/cv_template.md` — **the canonical CV structure every tailored `cv.md` must follow** (section order, letterhead shape, ATS rules). Fill it in; never restructure it.
- `references/cover_letter_template.md` — **the canonical cover-letter structure every tailored `cover_letter.md` must follow** (sender/recipient/Betreff/3 body paras/closing). Fill it in; never restructure it.
- `references/dashboard_template.html` — **the canonical applications dashboard**; `scripts/dashboard.py` fills its `__DATA__`/`__TODAY__` tokens. Follow it; don't build a dashboard from scratch.
- `references/german_cv.md` — German-market CV + cover-letter conventions.

State lives in `state/jobs.db`. Status lifecycle:
`NEW → RANKED → APPROVED → TAILORED → APPLIED → RESPONSE/REJECTED/GHOSTED`
and the happy ending: `RESPONSE → OFFER` (terminal).
(plus `SKIPPED` when the user rejects a job at review, `SKIPPED_LOW_MATCH` when the
deterministic match gate auto-parks a sub-threshold job (the user may override it
→ `APPROVED`), and `EXPIRED` when a pre-apply job ages past the freshness cutoff —
`python scripts/db.py expire --days 30`).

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
- The PAUSES themselves are non-negotiable (see steps 0, 3 and 5) — being concise
  means shorter messages, not skipping the human-in-the-loop checkpoints.

## The workflow: step 0 once, then steps 1–6 on repeat

Run these in order. **Respect the PAUSE points** — do not steamroll past the
user.

### 0. ONBOARDING — tailor the whole setup to THIS user  *(you ↔ user, then **PAUSE**)*

**Run this first whenever** any of `assets/profile/profile.yaml`,
`assets/profile/master_cv.md` or `search_config.yaml` is missing or still the
shipped template (e.g. `name: Your Name`, roles like `Werkstudent <Your Field>`,
placeholder cities) — and also when the user says their CV/goals changed, wants
to "re-target", or is setting the skill up for someone new. Never fetch or rank
against a template profile: the ranking would be meaningless.

**0.1 Get the CV.** Ask for it in one line: paste the text, or give a file path
(PDF / DOCX / MD). Read the WHOLE thing. It is the only source of facts about the
user — everything you write later must trace to it or to the user's answers.

**0.2 Ask only what the CV cannot tell you** — ONE message, a short numbered list,
each item pre-filled with your best guess from the CV so the user just corrects
it. Never ask something the CV already answers. Cover:
1. **What they want next** — the field(s)/kinds of role, and anything to avoid.
   Offer 2–4 concrete directions you inferred from their study, experience and
   projects (e.g. a mechanical-engineering student with a CAD internship →
   "design/Konstruktion, simulation, quality"), and ask which to keep.
2. **Employment type** — Werkstudent / internship (Pflicht- or freiwilliges
   Praktikum) / part-time / full-time / thesis; hours available; earliest start.
3. **Where** — home city, search radius, remote OK?, open to relocating?
4. **Work authorization** — citizen/EU, student permit, permit allowing full-time?
5. **Languages** — German and English levels (CEFR), and whether they can work in
   German.

**0.3 Derive the setup from the CV + answers** (this is the judgment work — do it
carefully; it decides what the user will ever see):
- `background` — field of study, degree level, current status, years of real
  experience, `experience_areas` (what they have actually *done*), industries.
- `targets.fields` / `targets.adjacent_fields` / `targets.avoid` — from 0.2 item 1,
  grounded in the background. Adjacent fields are ones the CV makes credible but
  that are not the main goal (they earn partial ranking credit).
- `targets.roles` **and** `search_config.yaml` `roles` — 6–12 search titles:
  for each target field, the titles real postings use, **in German and English**,
  prefixed for the employment type they can take (`Werkstudent …`, `Working
  Student …`, `Praktikum …`, `Junior …`, `Trainee …`, or plain titles for
  full-time). Base them on the user's field and experience — a business student
  gets "Werkstudent Controlling", not "Werkstudent Data Science". Prefer common
  title words over exotic ones (the boards match titles literally).
- `skills` — ONLY skills the CV evidences, grouped sensibly. Never add a skill
  because the target field expects it.
- `constraints` — language levels, `requires_english_working_language`,
  `seniority` (from years of experience), `employment_type`,
  `max_hours_during_semester` (students: 20), relocation.
- `domain` — the field vocabulary `ats_check.py` uses:
  `field_skills` = 30–60 hard skills/tools postings in the TARGET fields commonly
  name (lowercase; include ones the user lacks — they become the honest gap list
  and are policed by the anti-fabrication check); `signals` = 10–25 broad English
  **and German** field words (e.g. "konstruktion", "maschinenbau",
  "rechnungswesen") so narrative German postings are recognised; `synonyms` =
  German wordings of the user's OWN skills; `adjacent` = near-miss pairs to label
  (never credit). Set `include_builtin_vocab: true` only for software/data/AI
  profiles (the built-in lists cover that stack).
- `matching` — `base_location` = home city; add `city_coords` for the home city
  and nearby target cities if they are not in `ats_check.py`'s `CITY_COORDS`
  table (lat/lon, two decimals is enough); keep `min_match_score` 65 unless the
  user says otherwise.
- `master_cv.md` — the user's CV re-laid in the structure of
  `master_cv.example.md` (Summary, Skills, Experience, Projects, Education,
  Certifications — omit sections they have nothing for). **Transcribe, never
  embellish**: same facts, numbers, dates and wording; fix only formatting.
- `search_config.yaml` — `roles` as above, `locations` = home city + nearby
  cities within reach + `remote` if acceptable, `radius_km` from 0.2 item 3. For
  non-tech fields keep `bundesagentur` first (arbeitnow is mostly tech/English).

**0.4 Show, then PAUSE.** Present a compact summary — target fields, the role
list, locations, the key constraints, the top skills, and any CV gaps you noticed
(e.g. no German level stated) — and ask ONE question: "Save this setup? (default:
yes)". Only after a yes, write the three files. If any of them already exists with
real content, **do not overwrite it silently**: say which keys change and get a
yes for that. Then run `python scripts/db.py init` (safe to re-run) and continue
at step 1.

### 1. INTAKE — two paths into the pipeline

Jobs enter the tracker either **auto-fetched (1a)** or **pasted by the user (1b)**.
Both land as `NEW` and flow through the identical loop from step 2 onward.

#### 1a. FETCH — auto sources  *(script)*
Run `python scripts/fetch.py` (it reads `roles`/`locations`/`sources` from
`search_config.yaml`, dedups across sources, and inserts NEW jobs). Report how
many new jobs landed, per source. To retarget the search, edit
`search_config.yaml` — no code changes.

**Source reliability — learned the hard way, do not ignore:**
- ✅ **bundesagentur** and **arbeitnow** are the ONLY auto sources that produce
  applyable postings. Every successful application has come from these.
  bundesagentur covers every field; arbeitnow skews to tech and English-language
  roles, so for non-tech profiles bundesagentur + pasted JDs carry the search.
- ❌ **Aggregators** (jsearch, RapidJob, JobTeaser, SimplyHired, bebee,
  RemoteRocketship) yield dead links, login walls and expired postings — they have
  produced **zero** applications. Prefer `--source bundesagentur --source arbeitnow`.
- **When the pool dries up, broaden the search TERMS, not the page depth.** Deeper
  paging returns duplicates (~95% dupe rate); adding roles/cities to
  `search_config.yaml` surfaces genuinely new jobs.

#### 1b. PASTE-IN — LinkedIn · StepStone · Indeed · Xing  *(user + script)*
These portals carry many of the best roles but **cannot be fetched** (their terms
forbid scraping, they gate content behind logins, and they render listings via
JavaScript). So the **user is the fetcher** for them: they open the posting and
paste the job description into the chat.

When the user pastes a JD, write it to a temp file and run:

```bash
python scripts/add_job.py --company "<Company>" --title "<Exact job title>" \
  --location "<City>" --portal linkedin|stepstone|indeed|xing \
  --url "<posting URL>" --description-file <tmpfile>
```

It stores the job as `source=manual-<portal>`, status `NEW`, and prints the job id.
The source-independent fingerprint means a job we already auto-fetched is detected
as a duplicate rather than added twice. **Then continue at step 2 (RANK) exactly as
with a fetched job** — same rubric, same German-requirement screening, same
tailoring, same tracking. If the user pastes a JD without saying the company/title,
extract them from the JD text rather than asking.

Optionally retire stale leftovers first with `python scripts/db.py expire --days 30`
(moves not-yet-applied jobs older than N days to `EXPIRED`). At any point,
`python scripts/insights.py` shows the whole pipeline — the fastest way to see if
good jobs are piling up unactioned.

### 2. RANK  *(you, in-context)*

Pull every job still in `NEW` (`python scripts/db.py list NEW`, then read each
with `db.py show <id>` — the `description` field is what you score against). Read
`profile.yaml` `background`, `targets`, `skills`, `strengths`, and especially
`constraints`. Score each job **0–100** and give **2–4 short reasons**.

Every criterion below is measured against **this user's profile** — never against
a fixed field. (Older profiles without `background`/`targets`: use the roles in
`search_config.yaml` plus `master_cv.md` as the target, and suggest re-running
step 0 once to add those sections.)

**Scoring rubric — additive, then apply caps.**

Start at 0 and add:

| Component | Points | How to award |
|---|---|---|
| **Domain match** | 0–40 | Does the *actual work* (title + description, not just the title) match the user's `targets.fields` / `targets.roles`? Full 40 = squarely one of them; ~25 = one of `targets.adjacent_fields`, or the work clearly uses the user's `background.experience_areas`; ~10 = loosely related; 0 = unrelated or on `targets.avoid` — even if the title says "Werkstudent". |
| **Skills overlap** | 0–25 | Count distinct `profile.yaml` `skills` entries (leaf skills, any field: CAD tools, accounting software, lab methods, languages, frameworks…) that the description asks for. ~5 pts per solid hit, capped at 25. |
| **Employment-type fit** | 0–20 | The posting's type is one the user can take (`constraints.employment_type`, `availability`, `work_authorization`) = 20. Unstated = 12. A type they cannot take (e.g. Vollzeit/Festanstellung for a 20h-capped student; a Werkstudent role for someone not enrolled; a Pflichtpraktikum when they need a voluntary one) = 5. |
| **Seniority fit** | 0–10 | Matches `constraints.seniority` / `background.years_experience` = 10 (early_career: entry/junior/student/"keine Erfahrung nötig"; mid: 2–5 years; senior: lead roles). One level off = 5. Two levels above (e.g. Lead/Head/"5+ Jahre" for early_career) = 0. |
| **Language & location fit** | 0–5 | Working language the user can do (per `constraints`) and reachable (`matching` base + radius, genuine remote, or relocation allowed) = 5. Language above their level = 1. |

**Then apply caps** (take the *lowest* applicable cap — these encode the profile
`constraints`; a job can score high on paper yet still be a poor real-world fit):

- Unrelated domain (none of `targets.fields` / `adjacent_fields` /
  `experience_areas` in the actual work, or on `targets.avoid`) → **cap 25**.
- Employment type the user **cannot** take (see the table) with no compatible
  option mentioned → **cap 45**.
- Two or more seniority levels above the user (Lead/Head/Principal/Manager, or an
  experience demand far beyond `years_experience`) → **cap 35**.
- Requires German **above the candidate's level** → **cap 40**. If the profile
  `german_level` is A1/A2, this includes not just "fluent"/C1/C2/"verhandlungssicher"/
  "fließend"/"sehr gute Deutschkenntnisse" but also plain **"gute Deutschkenntnisse"**
  and any German-only posting where the *work itself* is German-language. Only a
  stated "Grundkenntnisse"/"basic German" or an explicitly English-working-language
  role escapes this cap. At B2 and above, only C1/C2/"verhandlungssicher"
  demands beyond their level trigger it; native/C2 speakers never hit it. The same
  logic applies to English if `constraints.english` is below what the posting
  demands.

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
*"Squarely in target field (matches SolidWorks, FMEA, GD&T); but full-time
permanent, not Werkstudent (hours conflict); German-language posting (A2 gap)."*

**Then run the deterministic match gate — REQUIRED, and it is the authority:**

```bash
python scripts/ats_check.py match <id>      # add --dry-run to score without gating
```

This computes a **deterministic `match_score` (0–100)** by exact overlap of the JD's
**must-haves / nice-to-haves** against skills the candidate **genuinely has**, plus a
commute/remote **location fit** from `profile.yaml` `matching`. Which requirement
words it recognises comes from `profile.yaml` `domain` (the user's field
vocabulary from step 0). It writes a human-
readable **Match Report** to `applications/<id>/match_report.md` and stores it. Rules:

- It credits **exact skills only** — Flask ≠ FastAPI, MySQL ≠ PostgreSQL, JS ≠ TS.
  Adjacencies are surfaced in the report as "adjacent (not counted)", never scored.
- If `match_score` is below `matching.min_match_score` (default 65), the job is
  **auto-queued `SKIPPED_LOW_MATCH`** with its Match Report — it does **not** proceed.
  Do not override this silently; only the user may resurrect it (→ `APPROVED`).
- Your qualitative rubric score above is context/color for the shortlist; the
  **deterministic `match_score` is what gates**. When they disagree, trust the gate
  and say so.

### 3. REVIEW  *(you → user, then **PAUSE**)*

Show a shortlist of all `RANKED` jobs **sorted by score descending** as a table:

```
#  Score  Title                                 Company              Location    Type         Why (one line)
```

Include the job `id`, both scores (`match_score` and your rubric score), and a
one-line reason (matched skills + main gap). Put a visual divider under
`match_score` 65 (the gate) so the user sees which you'd actually recommend. List
any `SKIPPED_LOW_MATCH` jobs **separately** as auto-gated, so the user can override
one to `APPROVED` after reading its Match Report. Then ask the user to **approve or
reject by id** (e.g. "approve 6, 10; skip the rest").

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
   `assets/profile/master_cv.md`, `references/cv_template.md` (the required CV
   structure), and `references/german_cv.md` for conventions.
2. Write two files into `applications/<id>/`:
   - `cv.md` — the tailored CV, built by filling in `references/cv_template.md`.
     **Follow that template exactly**: same section order (Skills → Experience →
     Projects → Education → Certifications — NO Summary section; drop Experience
     or Projects only if `master_cv.md` has none), same letterhead shape.
     Replace every `{{placeholder}}` and delete every `<!-- comment -->` — the
     finished file must contain neither.
   - `cover_letter.md` — the cover letter, built by filling in
     `references/cover_letter_template.md`. **Follow that template exactly**: same
     block order (sender → recipient → date → **Betreff** → salutation → 3 body
     paragraphs → closing). Replace every `{{placeholder}}` and delete every
     `<!-- comment -->`.

   Each file must be **plain, clean markdown — the file IS the finished
   document**. Never write tool-call scaffolding, XML/HTML tags (`</content>`,
   `</invoke>`, `</output>`), or a code-fence wrapper around the whole file. After
   writing, sanity-check that the last line is real CV/letter content, not a tag.

**Tailoring the CV** — fill `references/cv_template.md`; the rules below are baked
into it. You are *reordering, selecting, and rephrasing* from `master_cv.md`,
never inventing:
- **No Summary section.** The CV opens at Skills, right after the contact line.
- **Include ALL work experience and ALL projects** from `master_cv.md` — do not
  drop any. Order each list most-relevant-to-this-posting first (experience stays
  reverse-chronological if the posting is German-market) and rephrase each entry's
  angle toward the role, but every entry must appear.
- Reorder the skills so the posting's required skills that the candidate
  **genuinely has** appear first. Mirror the posting's exact keywords **only when
  they are true** (ATS matching), e.g. write "SolidWorks" if the posting says
  SolidWorks and the candidate lists it.
- Keep Education and Certifications intact.
- **Dashes:** never use an em-dash or en-dash anywhere — always a plain hyphen (-),
  including project titles, date ranges and the language line.
- The contact line always includes **LinkedIn**, and **GitHub** whenever the
  profile has one (`contact.github`).
- **ATS-friendly formatting:** plain markdown headings, normal bullet lists, no
  tables, no columns, no images. **Length: exactly two full pages** — render with
  md2pdf and check the page count; tune bullets/wording so page two is filled and
  nothing spills to a third page.
- **Never fabricate.** If the posting wants a skill the candidate lacks, do not
  claim it — foreground the closest *real* strength instead. If a must-have is
  genuinely missing, tell the user in your summary rather than papering over it.

**Cover letter** — fill `references/cover_letter_template.md`; the rules below are
baked into it. Short (≈180–250 words, one page), specific to *this* company
and role: name the company, connect 1–2 real projects or jobs to what they do,
state availability (from `profile.yaml` `availability`) and the candidate's real
language levels (from `constraints`) honestly. Follow
`references/german_cv.md` for German-market norms (contact block, date/place
line, formal greeting/closing). **Letter language:** if the candidate's German is
below B2, default to **English**; if the posting explicitly requires German, still
draft in English and **flag** that a German version is needed — do not
machine-write fluent German the candidate can't back up. If their German is B2 or
better, match the posting's language.

3. **Verify accuracy + ATS hygiene — HARD GATE, do this before anything else:**
   ```bash
   python scripts/ats_check.py verify <id>
   ```
   This checks that **every number, date, metric and named technology** in `cv.md`
   and `cover_letter.md` traces back to `master_cv.md` (the cover letter may also
   name the employer's own stack from the JD), and runs an **ATS lint** (single-
   column, standard headings, no tables/images/HTML, contact in body). It also
   enforces the **daily tailor cap** (`matching.daily_application_cap`). If it exits
   non-zero, **DO NOT mark the job TAILORED** — fix the flagged token (reword to the
   master's exact wording, or drop the claim) and re-run until it passes. **Accuracy
   is a hard constraint; keyword coverage is soft. When they conflict, accuracy wins
   and the job is not applied.** Never "fix" a fabrication flag by editing
   `master_cv.md` to match the CV — the master is the source of truth.
4. **Then check ATS coverage** (the under-sell guard):
   `python scripts/ats_check.py <id>` (add `--pdf applications/<id>/cv.pdf` once the PDF
   exists). If something on the **MISSING** line is genuinely true, add it back to
   `cv.md` (then re-run `verify`). **JD-fit** and its **gaps** line are awareness only —
   never fabricate them onto the CV.
5. Only once `verify` passes, mark it tailored:
   `python scripts/db.py set-status <id> TAILORED`.

**Optional — export PDFs.** If the user wants PDFs (many portals require them),
convert each file. Write body paragraphs as single lines in the `.md` so they
flow to full width; the letterhead/education lines stay on separate lines.

```bash
python scripts/md2pdf.py applications/<id>/cv.md           applications/<id>/cv.pdf
python scripts/md2pdf.py applications/<id>/cover_letter.md applications/<id>/cover_letter.pdf
```

For a German-market employer, also offer a German version (`cv_de.md`,
`cover_letter_de.md`) following `references/german_cv.md` — but only draft German
if the user asks; keep the honest language-level statement.

### 5. APPLY  *(user applies; you hand off links + paths, then **PAUSE**)*

**Do NOT drive a browser to apply.** Assisted-browser apply was tried and
rejected as slow and not worth it (the file-upload tool can't reach generated
files, and the final submit is the user's anyway). The handoff, per job:

1. One-line summary of what you tailored + any missing must-haves you flagged.
2. **The apply URL.**
3. **Both PDF paths as full, absolute, copy-pasteable Windows paths** — every time,
   without being asked. Not a markdown link, not a repo-relative path, not "the two
   PDFs in applications/<id>/". The user opens them in a file picker, so only the
   full path is usable. Build them from the skill's own install location:
   ```
   <SKILL_ROOT>\applications\<id>\cv.pdf
   <SKILL_ROOT>\applications\<id>\cover_letter.pdf
   ```
   where `<SKILL_ROOT>` is wherever this skill is installed.
Then **STOP.** The user applies themselves and reports back ("applied to X", "X no
longer available", or pastes a rejection). When they paste a form question ("notice period?",
"why did you apply?"), give a ready-to-paste answer grounded in `profile.yaml` /
`master_cv.md`.

**Hard rules:** never open a portal or fill a form on the user's behalf; never fabricate an
answer to a form field — surface the gap instead. The loop is resumable.

### 6. TRACK  *(script)*

When the user reports back, record it with `scripts/track.py`:

```bash
python scripts/track.py applied  <id> --note "applied via <where>"   # TAILORED -> APPLIED
python scripts/track.py response <id> --note "recruiter call"        # APPLIED  -> RESPONSE
python scripts/track.py rejected <id>                                # APPLIED  -> REJECTED
python scripts/track.py ghosted  <id>                                # APPLIED  -> GHOSTED
python scripts/track.py offer    <id> --note "contract signed"        # RESPONSE -> OFFER
python scripts/track.py note     <id> "any free-form note"
python scripts/track.py board                                        # show the pipeline
```

After recording, **return to step 4** for the next `APPROVED` job. Repeat until
the `APPROVED` queue is empty, then offer to FETCH again. Because all state is in
`state/jobs.db`, you can resume any time: `APPROVED` = queued to tailor,
`TAILORED` = written and waiting to apply, `APPLIED` = waiting on an outcome.

### Dashboard  *(script + Artifact)*
When the user asks to see the dashboard, run `python scripts/dashboard.py` (it fills
`references/dashboard_template.html` from the tracker into `state/dashboard.html`),
then publish that HTML file as an Artifact. Rerun to refresh — never hand-write or
hand-edit the dashboard. It headlines the pipeline numbers and keeps imported history
(`external-*`) separate, so the figures can't be misread.

## Reading the tracker (avoid a known mis-analysis)
`state/jobs.db` mixes two very different kinds of row. Do not blend them:
- **`external-*`** (`external-sheet`/`-gmail`/`-gmail-only`) = a ONE-TIME IMPORT of
  the user's OWN application history (Google Sheet + Gmail), from **before this tool
  existed**. Nothing fetches from them; they are unscored by design and skew old.
  **Never** compare their rejection rate to fetch sources or suggest "stop pulling"
  from them — they are read-only history.
- **`manual-*`** = pasted JDs (primary channel). **`bundesagentur`/`arbeitnow`** =
  reliable auto-fetch. **`jsearch`/aggregators** = dead links, 0 applications.
A large `NEW` count is normal (we screen selectively, not rank-everything). The
`TAILORED` list is NOT a "just send these" queue — check each row's `notes` (some are
dead-ended or deliberately parked). `insights.py` already reports these correctly.

## Guardrails

- **Never fabricate** skills, employers, dates, numbers, or achievements.
  Everything in a tailored CV must trace to `master_cv.md`, and this is **enforced**
  by `ats_check.py verify` — it must pass before a job becomes `TAILORED`. Do not
  edit `master_cv.md` to satisfy the check; fix the generated file instead.
- **Accuracy is a hard constraint; keyword coverage is soft.** When they conflict,
  accuracy wins and the application is skipped, not shipped.
- **The deterministic `match_score` gates**, not vibes. Sub-threshold jobs go to
  `SKIPPED_LOW_MATCH`; never hand-wave a weak match past the gate. Exact skills
  only — no adjacent credit (Flask ≠ FastAPI, MySQL ≠ PostgreSQL, JS ≠ TS).
- **Honor constraints** from profile.yaml when ranking: roles demanding a language
  level, employment type or seniority the user doesn't have are poor fits and must
  be down-ranked.
- **Targeting comes from the user, never from this file.** Roles, fields, skills
  and vocabulary are derived from the user's CV and answers in step 0. Don't steer
  anyone toward a field their background doesn't support, and don't add a skill to
  the profile because their target field expects it.
- **One job at a time** through tailor/apply. The loop is resumable via SQLite —
  you can stop and pick up where the statuses left off.
