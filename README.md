# job-fetcher — a human-in-the-loop job-search skill for Claude Code

A [Claude Code](https://claude.com/claude-code) **skill** that runs an end-to-end
job-search loop:

```
ONBOARD (once) → FETCH → RANK → REVIEW → TAILOR → APPLY → TRACK
```

**It works for any field.** On first use it reads your CV and asks a few questions
(what you want next, employment type, location, languages), then derives the
role titles to search for, the ranking criteria and the keyword vocabulary from
*your* background — a mechanical-engineering student, a marketing graduate and a
data-science student each get their own setup.

**Claude itself is the intelligence.** It scores each job for fit and writes a
tailored CV + cover letter *in-context*, grounded only in your real profile — no
external LLM API, no keys. The deterministic parts (fetching jobs, dedup, SQLite
storage, status tracking, PDF export) are plain Python scripts. The loop is
**human-in-the-loop and resumable**: it pauses for you to approve a shortlist and
to apply manually.

Jobs are fetched from pluggable **sources** (enable them in `search_config.yaml`):

- **bundesagentur** — Bundesagentur für Arbeit "Jobsuche" API. Free, no key, strong German + Werkstudent coverage.
- **arbeitnow** — Arbeitnow job-board feed. Free, no key, German/EU + remote.
- **jsearch** — JSearch via RapidAPI = **Google for Jobs (LinkedIn, Indeed, Glassdoor…)**. Needs a free `JSEARCH_API_KEY` (see `.env.example`); auto-skips if unset.
- **adzuna** — Adzuna aggregator, good German coverage. Needs a free `ADZUNA_APP_ID` + `ADZUNA_APP_KEY`; auto-skips if unset.

Adding another source is a single generator registered in `fetch.py`'s `SOURCE_ITERATORS`.
The same posting arriving from two different boards is **de-duplicated automatically**
(a source-independent fingerprint on company + title + city), and fetches **retry with
backoff** on throttling/5xx so one blip doesn't drop a whole page.

### LinkedIn · StepStone · Indeed · Xing → paste the JD instead

These portals carry many of the best roles but **can't be fetched**: their terms
forbid scraping, they gate listings behind logins, and they render content via
JavaScript. So **you** are the fetcher for them — open the posting, copy the job
description, and add it to the same pipeline:

```bash
python scripts/add_job.py --company "SAP" --title "Working Student AI Quality" \
  --location Walldorf --portal linkedin \
  --url "https://www.linkedin.com/jobs/view/4422053681" --description-file jd.txt
# ...or pipe it:  cat jd.txt | python scripts/add_job.py --company X --title Y --portal stepstone
```

The job lands as `source=manual-<portal>`, status `NEW`, and flows through the exact
same loop (rank → review → tailor → apply → track). In Claude Code you can simply
**paste the job description into the chat** and it will do this for you.

> **Source reliability (measured):** every successful application has come from
> **bundesagentur**, **arbeitnow**, or a **pasted JD**. Aggregator sources (jsearch,
> RapidJob, JobTeaser, SimplyHired, RemoteRocketship) produced dead links and expired
> postings — zero applications. When the pool dries up, **broaden the search terms**
> in `search_config.yaml`; deeper paging just returns duplicates.

> Note: LinkedIn, Indeed, and Xing have **no free/official job-search API** and block scraping — `jsearch` is the legitimate way to reach LinkedIn/Indeed listings (via Google for Jobs).

---

## What's in the box

| Path | What it is |
|------|-----------|
| `SKILL.md` | The skill definition Claude reads: onboarding (step 0), the 6-step loop, the profile-driven fit-scoring rubric, and tailoring guidance. |
| `search_config.example.yaml` | Template for **the one place to change what gets fetched** — roles, locations, sources, radius, recency. Onboarding writes `search_config.yaml` (git-ignored) from your background. |
| `.env.example` | Template for the optional API keys (`JSEARCH_API_KEY`, `ADZUNA_APP_ID`/`ADZUNA_APP_KEY`). Copy to `.env`. |
| `assets/profile/*.example.*` | Templates for `profile.yaml` (background, targets, skills, constraints, field vocabulary) + `master_cv.md`. Onboarding fills them from your CV (they stay local / git-ignored). |
| `scripts/db.py` | SQLite schema + status state machine; two-level dedup and job expiry. |
| `scripts/fetch.py` | Multi-source fetch (bundesagentur · arbeitnow · jsearch · adzuna) → normalize → dedup → insert, with retry/backoff. |
| `scripts/add_job.py` | **Manual intake** — add a job from a pasted JD (LinkedIn/StepStone/Indeed/Xing) into the same pipeline. |
| `scripts/insights.py` | Pipeline health — funnel, stall detector, score distribution, staleness, source ROI, outcome rates. |
| `scripts/ats_check.py` | Match gate, keyword coverage and anti-fabrication check. Its field vocabulary comes from `profile.yaml` → `domain` (built-in data/AI/software lists as fallback). |
| `scripts/track.py` | Record application outcomes; show the pipeline board. |
| `scripts/dashboard.py` | Generate the applications dashboard (`state/dashboard.html`) from `references/dashboard_template.html`; publish as an Artifact. |
| `scripts/md2pdf.py` | Convert a tailored `.md` to a styled PDF (via headless Chrome/Edge). |
| `references/german_cv.md` | German-market CV + cover-letter conventions. |

---

## Requirements

- **Python 3.9+**
- `pip install -r requirements.txt`  (just `requests` + `PyYAML`)
- **Google Chrome or Microsoft Edge** — only needed for PDF export (`md2pdf.py`).
- **Claude Code** — to run the interactive loop. (The scripts also run standalone.)

---

## Install as a Claude Code skill

Claude Code auto-discovers skills placed in a `skills/` directory. Put this folder there.

**Personal skill (available in every project) — recommended:**

```bash
# macOS / Linux
git clone https://github.com/yuvrajghag5/job-fetcher.git ~/.claude/skills/job-fetcher
```

```powershell
# Windows (PowerShell)
git clone https://github.com/yuvrajghag5/job-fetcher.git "$env:USERPROFILE\.claude\skills\job-fetcher"
```

**Or project-scoped** (only inside one repo): clone into `<your-project>/.claude/skills/job-fetcher` instead.

The folder **must** contain `SKILL.md` at its top level (it does). Start (or
restart) Claude Code and the skill is live — you can confirm by just asking it to
"find jobs", or by typing `/job-fetcher`.

---

## First-time setup (2 minutes)

From the installed skill folder:

```bash
# 1. install deps
pip install -r requirements.txt

# 2. + 3. profile and search config: let Claude do it (recommended).
#   Open Claude Code and say "set up my job search" - then paste your CV or give
#   its file path. Claude asks a few questions and writes profile.yaml,
#   master_cv.md and search_config.yaml (all git-ignored) for you to confirm.
#   By hand instead: copy the three *.example.* files and fill them in:
#     cp assets/profile/profile.example.yaml assets/profile/profile.yaml
#     cp assets/profile/master_cv.example.md  assets/profile/master_cv.md
#     cp search_config.example.yaml           search_config.yaml

# 4. (optional) enable the keyed sources
cp .env.example .env
#   → jsearch (LinkedIn/Indeed): paste a free RapidAPI key into JSEARCH_API_KEY
#   → adzuna: paste a free ADZUNA_APP_ID + ADZUNA_APP_KEY
#   → skip either and it just skips itself; bundesagentur + arbeitnow always run

# 5. initialize the local database
python scripts/db.py init

# 6. check it works
python scripts/fetch.py --dry-run    # previews a fetch, writes nothing
python scripts/track.py board        # prints an (empty) pipeline board
```

That's it — the two default sources need no keys (see **Secrets** below).
Full step-by-step with screenshots of every file to edit: [`SETUP.md`](SETUP.md).

---

## Usage

### The easy way — talk to Claude Code

Open Claude Code in the skill folder (or anywhere, if installed as a personal
skill) and say things like:

- *"set up my job search"* + your CV → onboarding (first time, or when your goals change)
- *"find jobs"* / *"any new working-student roles"*
- *"rank these"* → review the shortlist → *"approve 1 and 4"*
- *"tailor my CV for job 1"* → *"make PDFs"*
- *"I applied to job 1"* / *"what's the status of my applications?"*

Claude runs the scripts, scores fit, writes the tailored documents, and **pauses**
for your approvals — following `SKILL.md`.

### The manual way — run the scripts yourself

```bash
python scripts/fetch.py                       # fetch using search_config.yaml
python scripts/fetch.py --dry-run             # preview without writing
python scripts/insights.py                    # pipeline health / where things are stuck
python scripts/db.py list NEW                 # see fetched jobs
python scripts/db.py show 1                   # full detail of one job
python scripts/db.py set-status 1 APPROVED    # move through the pipeline
python scripts/db.py expire --days 30         # retire stale pre-apply jobs
python scripts/ats_check.py 1                 # keyword coverage of applications/1/cv.md
python scripts/track.py applied 1 --note "…"  # record an outcome
python scripts/track.py response 1            # they replied / interview
python scripts/track.py offer 1               # you got the job
python scripts/track.py rejected 1
python scripts/track.py board                 # pipeline overview
python scripts/md2pdf.py applications/1/cv.md applications/1/cv.pdf
```

Status lifecycle:

```
NEW → RANKED → APPROVED → TAILORED → APPLIED → RESPONSE → OFFER
                                          ↘ REJECTED / GHOSTED
```

`OFFER` is the happy terminal state — you got the job. Plus `SKIPPED` for jobs you
reject at review, and `EXPIRED` for pre-apply jobs that age past the freshness
cutoff. All state lives in `state/jobs.db`, so you can stop and resume any time.

---

## Change what gets fetched — `search_config.yaml`

Onboarding writes it for you (role titles in German and English, derived from
your field and experience); your copy is git-ignored, so you can pull updates
without conflicts. It is the single knob for retargeting the search — edit it by
hand, or ask Claude to re-run onboarding when your goals change:

```yaml
roles:                       # e.g. for a mechanical-engineering student
  - Werkstudent Konstruktion
  - Working Student Mechanical Engineering
  - Praktikum Maschinenbau
locations:
  - Your City
  - remote
radius_km: 50
results_per_page: 25
max_pages: 2
published_within_days: 30
```

`fetch.py` runs one query per (role × location). CLI flags
(`--role`, `--location`, `--umkreis`, …) override the file for one-off runs.

---

## Secrets

**Only one, and only if you want LinkedIn/Indeed coverage.** The Bundesagentur
API uses a **public, static key** (`jobboerse-jobsuche`) that's safe to commit —
`fetch.py` uses it by default. Arbeitnow needs no key. The **jsearch** source
needs your own free RapidAPI key in `JSEARCH_API_KEY`; if unset it just skips.

`fetch.py` auto-loads `<skill-root>/.env` (a tiny stdlib loader — no dependency),
so just `cp .env.example .env` and paste your key there. `.env` is git-ignored,
so the key never lands in the repo. A real environment variable still wins over
`.env` if you'd rather export it. To subscribe to JSearch: create a free RapidAPI
account, open the **JSearch** API (by OpenWeb Ninja), and subscribe to the free
**Basic** plan — the key then works.

---

## Privacy

These are **git-ignored** and never committed:

- `assets/profile/profile.yaml`, `assets/profile/master_cv.md` — your details
- `search_config.yaml` — your search terms
- `applications/` — generated CVs, cover letters and PDFs
- `state/` — the database and generated dashboard
- `.env` — your API keys
- `dashboard_data.json` — exported application history

Only code, workflow, and `*.example.*` templates are tracked. Before pushing a fork
publicly, see the verification snippet in [`SETUP.md`](SETUP.md#privacy).

---

## How ranking works (so you can trust the shortlist)

Claude scores each job 0–100 by an additive rubric (domain match, skills overlap,
employment-type fit, seniority, language/location) and then applies caps that
encode your `constraints`. Every criterion is measured against **your** profile:
"domain match" means your target fields from onboarding, "seniority fit" means
your years of experience, and the language cap uses your real German/English
levels (e.g. a German-fluency-required role is down-ranked for an A2 speaker but
not for a C1 speaker). A deterministic match gate then checks the posting's
must-haves against the skills you really have. It always reads the **full** job
description before scoring, and it **never fabricates** experience you don't
have. See the rubric in `SKILL.md`.

---

## Data source & attribution

Job data © Bundesagentur für Arbeit, via the public Jobsuche API. This project is
an independent tool and is not affiliated with or endorsed by the Bundesagentur
für Arbeit. Respect their terms and keep request volumes reasonable.

## License

[MIT](LICENSE) © 2026 Yuvraj.
