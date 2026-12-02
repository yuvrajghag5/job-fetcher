# German-market CV & cover-letter conventions

Reference for the TAILOR step. The German (DACH) hiring market has firm norms
that differ from US/UK résumés. Follow these when writing `cv.md` and
`cover_letter.md`. **Never fabricate to satisfy a convention** — if a section
can't be filled truthfully, leave it out.

## CV (Lebenslauf)

**Length & layout**
- 1–2 pages, reverse-chronological ("umgekehrt chronologisch"): most recent
  first, within each section.
- Clear sections with standard names. German or English headers are both fine —
  match the language of the posting.
- ATS-friendly: single column, no text boxes/tables/graphics, standard fonts,
  real headings. (Many DACH employers use ATS; keep keywords from the posting
  that are genuinely true.)

**Typical section order**
1. **Kontakt / Header** — name, city, email, phone, LinkedIn (and GitHub or a
   portfolio link if the candidate has one). A city line (city is enough) is
   normal and expected.
2. **Kurzprofil / Summary** — 2–3 lines. Optional but useful for early-career.
3. **Berufserfahrung / Experience** (or **Projekte / Projects** when experience
   is thin — legitimate for students; lead with substantive projects).
4. **Ausbildung / Education** — degree, institution, city, dates, grade.
   German grades run 1.0 (best) – 4.0 (pass); include them (e.g. "Note 1.4") —
   they carry real weight here.
5. **Kenntnisse / Skills** — grouped; list languages with CEFR levels
   (e.g. Deutsch B1, Englisch C1 — the candidate's real levels from profile.yaml).
6. **Zertifikate / Certifications**.

**Dates & format**
- Month/Year, e.g. `10/2025 – heute` (or `– Present`). Be consistent.
- Use European date style `TT.MM.JJJJ` (`07.07.2026`) in the letter's date line.

**What German CVs expect that others may not**
- **Grades** for degrees (see above).
- **Language levels** stated explicitly with CEFR (A1–C2).
- A short, factual tone — no over-claiming.

**What to SKIP (modern German practice)**
- No need for a photo, date of birth, marital status, or nationality — once
  common, now optional and increasingly omitted; don't invent them.
- No references list; "Referenzen auf Anfrage" is unnecessary.
- No hand-drawn skill bars / percentages — they read as filler and hurt ATS.

## Cover letter (Anschreiben)

The Anschreiben is taken seriously in Germany — often more than in the US.

**Structure**
- **Sender block** (your name, city, email, phone) top-left or as a header.
- **Recipient block** — company name and, if known, the contact person. If the
  posting names a recruiter (e.g. "Annekatrin"), address them directly.
- **Place + date line**, right- or left-aligned: `<City>, 07.07.2026`.
- **Subject line (Betreff)** in bold, no "Re:", e.g.
  **Bewerbung als Werkstudent Konstruktion (w/m/d)** — mirror the exact job title
  and any reference number from the posting.
- **Salutation** — formal: `Sehr geehrte Frau <Name>,` / `Sehr geehrter Herr
  <Name>,` or `Sehr geehrte Damen und Herren,` if no name. In English:
  `Dear Ms <Name>,`. (Some modern startups use "Du"/first names in the posting —
  mirror their register if they clearly invite it.)
- **Body**, ~180–250 words, 3 short paragraphs:
  1. Why this company/role specifically (name them; show you read the posting).
  2. 1–2 real projects/skills mapped to their needs — concrete, not generic.
  3. Availability (hours, employment type, earliest start — from profile.yaml),
     language levels honestly, and a confident closing line requesting an interview.
- **Closing** — `Mit freundlichen Grüßen` / `Kind regards`, then your name.

**Tone**
- Formal, specific, and honest. State the candidate's real language levels
  (profile.yaml -> constraints) plainly — do not imply fluency they lack.

## Language decision (read profile.yaml -> constraints.german_level)

- **German B2 or better:** write in the posting's language.
- **German below B2: default to English.** Many DACH employers accept English
  applications, and an English letter is far safer than machine-generated German
  the candidate can't stand behind in an interview.
- If the posting is in English or says "English is our working language" →
  English throughout, no caveat needed.
- If the posting **explicitly requires German** (e.g. "Deutsch mind. C1",
  "verhandlungssicheres Deutsch", "sehr gute Deutschkenntnisse"): draft in
  English **and flag to the user** that (a) a German version is needed and
  (b) the German-level requirement may be a genuine blocker — surface it, don't
  hide it. Never fake fluent German.

## Quick pre-send checklist

- [ ] 1–2 pages, reverse-chronological, single column, ATS-safe.
- [ ] Degree grades and CEFR language levels present and truthful.
- [ ] No photo/DOB/marital status invented; no skill bars.
- [ ] Letter names the company (and contact person if known) and mirrors the
      exact job title in the Betreff.
- [ ] Availability + honest language levels (as in profile.yaml) stated.
- [ ] Every claim traces back to `assets/profile/master_cv.md`.
