# Setup — install job-fetcher as a Claude Code skill

A step-by-step guide to get this skill running on your own machine. Takes about
5 minutes. Everything personal stays local — see [Privacy](#privacy).

- [1. Prerequisites](#1-prerequisites)
- [2. Install the skill](#2-install-the-skill)
- [3. Configure your profile & search](#3-configure-your-profile--search)
- [4. (Optional) enable keyed sources](#4-optional-enable-keyed-sources)
- [5. Initialize the database](#5-initialize-the-database)
- [6. Verify it works](#6-verify-it-works)
- [7. Use it](#7-use-it)
- [Privacy](#privacy)
- [Troubleshooting](#troubleshooting)

---

## 1. Prerequisites

| Need | Why |
|------|-----|
| **Python 3.9+** | Runs the fetch/track/dashboard scripts. Check: `python --version` |
| **pip packages:** `requests`, `pyyaml` | HTTP + config parsing. `pip install -r requirements.txt` in step 2. |
| **Claude Code** | Drives the interactive loop (ranking + tailoring). [Get it here](https://claude.com/claude-code). |
| **Google Chrome or Microsoft Edge** *(optional)* | Only for PDF export (`md2pdf.py`). Skip if you don't need PDFs. |

No LLM API key is required — Claude Code *is* the model. The two default job
sources (bundesagentur, arbeitnow) need no keys either.

---

## 2. Install the skill

Claude Code auto-discovers any folder containing a `SKILL.md` under a `skills/`
directory. Clone this repo into one.

**Personal skill — available in every project (recommended):**

```bash
# macOS / Linux
git clone https://github.com/<you>/job-fetcher.git ~/.claude/skills/job-fetcher
```

```powershell
# Windows (PowerShell)
git clone https://github.com/<you>/job-fetcher.git "$env:USERPROFILE\.claude\skills\job-fetcher"
```

**Or project-scoped — only inside one repo:** clone into
`<your-project>/.claude/skills/job-fetcher` instead.

> **Tip (keep the repo elsewhere):** if you'd rather keep the clone in your own
> working directory, create it there and link it into the skills folder:
> ```bash
> # macOS / Linux
> ln -s /path/to/job-fetcher ~/.claude/skills/job-fetcher
> ```
> ```powershell
> # Windows (PowerShell, run as admin) — directory junction
> New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\job-fetcher" -Target "C:\path\to\job-fetcher"
> ```

Then install the Python deps (from the skill folder):

```bash
pip install requests pyyaml
```

---

## 3. Configure your profile & search

The skill ships **only templates**. Your private copies are git-ignored, so your
data is never committed.

### Recommended: let Claude onboard you

Open Claude Code and say *"set up my job search"*, then paste your CV or give its
file path (PDF / DOCX / MD). Claude reads it and asks only what the CV can't
answer: what you want next, employment type, where, work permit, language
levels. It then derives everything from **your** background — the role titles
to search for (German + English), the fields that count as a match, your skills,
your constraints, and your field's keyword vocabulary — and shows you a summary
before writing:

- `assets/profile/profile.yaml`
- `assets/profile/master_cv.md` (your CV, transcribed — nothing embellished)
- `search_config.yaml`

Re-run it any time your CV or goals change (*"re-target my job search"*).
Skip to [step 4](#4-optional-enable-keyed-sources).

### Or by hand

```bash
# from the skill folder
cp assets/profile/profile.example.yaml  assets/profile/profile.yaml
cp assets/profile/master_cv.example.md  assets/profile/master_cv.md
cp search_config.example.yaml           search_config.yaml
```

```powershell
# Windows (PowerShell)
Copy-Item assets/profile/profile.example.yaml assets/profile/profile.yaml
Copy-Item assets/profile/master_cv.example.md assets/profile/master_cv.md
Copy-Item search_config.example.yaml          search_config.yaml
```

Now edit the three config files:

1. **`assets/profile/profile.yaml`** — who you are: name, contact, `background`
   (field of study, experience), `targets` (fields and role titles you want),
   skills, work-authorization, availability, **constraints** (language level,
   hours cap, seniority) and `domain` (your field's keywords). This drives how
   Claude ranks fit.
2. **`assets/profile/master_cv.md`** — your full, real CV. This is the **single
   source of truth** for tailoring: Claude only reorders/selects/rephrases from
   here, it never invents experience. Put everything true about you in it.
3. **`search_config.yaml`** — *what* to search for: `roles`, `locations`,
   `radius_km`, `published_within_days`, and which `sources` to enable. The
   shipped example carries placeholder roles (`Werkstudent <Your Field>`) and
   cities (`Your City`) - replace them, or fetch returns nothing useful.

---

## 4. (Optional) enable keyed sources

`bundesagentur` and `arbeitnow` work with no key. Two extra sources need free
keys; without them they simply skip themselves.

```bash
cp .env.example .env      # (PowerShell: Copy-Item .env.example .env)
```

Then paste keys into `.env`:

- **`JSEARCH_API_KEY`** — LinkedIn/Indeed coverage via JSearch. Create a free
  [RapidAPI](https://rapidapi.com) account, subscribe to the **JSearch** API's
  free *Basic* plan, copy the key.
- **`ADZUNA_APP_ID`** + **`ADZUNA_APP_KEY`** — Adzuna aggregator, free tier.

`.env` is git-ignored — keys never land in the repo. A real environment variable
overrides `.env` if you prefer to export it.

> **Reality check:** measured across real use, every successful application came
> from **bundesagentur**, **arbeitnow**, or a **pasted job description**.
> Aggregators mostly yield dead/expired links. You can happily run with no keys.

---

## 5. Initialize the database

```bash
python scripts/db.py init
```

This creates `state/jobs.db` (also git-ignored). Everything the pipeline tracks
lives here, so you can stop and resume any time.

---

## 6. Verify it works

```bash
python scripts/fetch.py --dry-run     # preview a fetch without writing
python scripts/track.py board         # should print an (empty) pipeline board
```

Then start (or restart) **Claude Code** in the skill folder — or anywhere, if you
installed it as a personal skill — and confirm the skill is live by typing:

```
/job-fetcher
```

…or just asking it to *"find jobs"*. If Claude picks up the workflow, you're set.

---

## 7. Use it

**The easy way — talk to Claude Code:**

- *"set up my job search"* + your CV → onboarding (first time / goals changed)
- *"find jobs"* / *"any new working-student roles"*
- paste a LinkedIn/StepStone/Indeed/Xing job description → it enters the pipeline
- *"rank these"* → review shortlist → *"approve 1 and 4"*
- *"tailor my CV for job 1"* → *"make PDFs"*
- *"I applied to job 1"* / *"what's the status of my applications?"*
- *"show me the dashboard"*

Claude runs the scripts, scores fit, writes tailored documents, and **pauses** for
your approvals — following `SKILL.md`.

**The manual way — run the scripts yourself:** see the *Usage* section in
[`README.md`](README.md) for the full command list.

---

## Privacy

The following are **git-ignored and never committed** (verify in `.gitignore`):

- `assets/profile/profile.yaml` and `assets/profile/master_cv.md` — your details
- `search_config.yaml` — your own roles/locations (the `.example` ships instead)
- `applications/` — generated CVs / cover letters / PDFs
- `state/` — the local database and generated dashboard
- `.env` — your API keys
- `dashboard_data.json` — any exported application-history dump

Only the code, workflow, templates, and `*.example.*` files are tracked. **If you
fork and push this repo publicly, review `.gitignore` first** and confirm no
personal file is staged:

```bash
git status --short
git ls-files | grep -Ei "profile\.yaml|master_cv\.md|search_config\.yaml|\.env$|jobs\.db"  # prints nothing
```

---

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `ModuleNotFoundError: requests` / `yaml` | `pip install -r requirements.txt` (check you're on the right Python: `python -m pip install -r requirements.txt`). |
| Claude Code doesn't see the skill | Ensure `SKILL.md` sits at the **top level** of the installed folder, then restart Claude Code. Confirm the path is under a `skills/` dir. |
| `fetch.py` returns 0 new jobs | First run? Check the placeholder roles/cities in `search_config.yaml` were replaced (onboarding does this). Otherwise normal once the pool is picked over — **broaden the terms** in `search_config.yaml` (add roles/cities); deeper paging just returns duplicates. |
| jsearch/adzuna "skipped" | Expected when their keys aren't set in `.env`. bundesagentur + arbeitnow still run. |
| `! HTTP 403` from **bundesagentur** | The Jobsuche API is refusing the request at the edge (empty body, 403 regardless of key). Usually rate-limiting or an IP/network block rather than a bad key - the key `jobboerse-jobsuche` is public and static. Wait, retry later, or try another network. `arbeitnow` and pasted JDs keep working meanwhile; `fetch.py` logs the 403 and carries on to the other sources. |
| PDF export fails | Install Chrome or Edge; `md2pdf.py` drives it headless. Only needed for PDFs. |
| Dashboard header shows a generic name | It reads `name:` from your local `profile.yaml`; make sure you created and filled it (step 3). |
