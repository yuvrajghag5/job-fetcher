<!--
  ============================================================================
  CV TEMPLATE  -  the canonical structure EVERY tailored `cv.md` must follow.
  ============================================================================
  The TAILOR step fills this in per job. It is a FORMAT contract, not content:
  section order, heading levels and the letterhead shape never change - only the
  wording inside changes, and every word must trace to assets/profile/master_cv.md.

  HOW TO USE
  1. Copy this structure into applications/<id>/cv.md.
  2. Replace every {{PLACEHOLDER}} with real, tailored content from master_cv.md.
  3. DELETE every <!-- comment --> line. The finished cv.md must contain NO
     comments and NO {{...}} - md2pdf.py renders comments as literal text.

  RULES (do not break)
  • NO Summary section. The CV starts at Skills, straight after the contact line.
  • Include ALL of the candidate's work experience and ALL projects from
    master_cv.md - do NOT drop any. Order them most-relevant-to-this-posting first;
    rephrase each entry's angle toward the role, but every entry stays on the CV.
  • Experience / Projects: if master_cv.md has no entries for one of them, delete
    that whole section (heading included) - never invent filler.
  • Never fabricate. Reorder, select and rephrase from master_cv.md only.
  • Mirror the posting's exact keywords ONLY when they are genuinely true (ATS).
  • DASHES: never use an em-dash (—) or en-dash (–). Always a plain hyphen (-),
    including inside project titles, date ranges and the language line.
  • Education and Certifications stay factual - reorder, never invent.
  • ATS-friendly: plain markdown only. No tables, no columns, no images.
  • LENGTH: the finished CV must fill EXACTLY TWO pages - not 1.5, not 2.5. With
    all entries included it should land near two full pages; tune bullet count and
    wording so page two is comfortably filled and nothing spills onto a third page.
    Always render and check the page count before finishing.
  • Section order is FIXED: Skills -> Experience -> Projects -> Education ->
    Certifications (minus any section master_cv.md has nothing for).

  LETTERHEAD / md2pdf CONTRACT (keep this exact shape so the PDF styles right)
  • Line 1: "# Full Name"           -> rendered as the name (H1)
  • Next non-empty line: role line  -> rendered as the subtitle
  • Next non-empty line: contact    -> rendered as the contact strip
  Keep those as the first three content lines, each separated by a blank line.
-->

# {{FULL_NAME}}

{{TARGET_ROLE_LINE}}
<!-- subtitle: mirror the posting's role, e.g. "Werkstudent Konstruktion" or
     "Marketing · Working Student". Keep it short (2-5 words). -->

{{CITY}} · {{PHONE}} · {{EMAIL}} · [LinkedIn]({{LINKEDIN_URL}}) · [GitHub]({{GITHUB_URL}})
<!-- contact strip: one line, " · "-separated. Always include LinkedIn; include
     GitHub only if profile.yaml -> contact.github is set (drop it otherwise). -->

---

## Skills

<!-- 6-8 bold-prefixed bullets. Order the categories so the posting's required skills
     the candidate GENUINELY has come first. Use the posting's exact terms only when true. -->
- **{{Most-relevant category}}:** {{comma-separated skills from master_cv.md}}
- **{{Category}}:** {{skills}}
- **{{Category}}:** {{skills}}
- **{{Category}}:** {{skills}}
- **Languages:** {{LANGUAGES}}
<!-- Take the levels from profile.yaml -> constraints (english, german_level, and
     any other languages in master_cv.md). Use one phrasing, identical in the cover
     letter, e.g. "English - C2 (full professional proficiency); German - B1". -->

---

## Experience

<!-- ALL jobs / internships / working-student roles from master_cv.md, reverse-
     chronological. Delete this whole section if master_cv.md has none. -->

### {{Job Title}} - {{Employer}}, {{City}} · {{start - end}}
- {{Responsibility or result, tools/methods used, traceable to master_cv.md}}
- {{Responsibility or result}}

---

## Projects

<!-- ALL projects from master_cv.md, ordered most-relevant-first. Retitle the angle
     toward the role. Start each bullet with a strong past-tense verb; quantify where
     the master CV supports it. Do NOT drop any project - the full list must appear.
     Delete this whole section if master_cv.md has no projects. -->

### {{Project Title}} - {{angle for this role}} · {{date}}
- {{Action + tech + outcome, traceable to master_cv.md}}
- {{Action + tech + outcome}}

### {{Project Title}} - {{angle for this role}} · {{date}}
- {{Action + tech + outcome}}
- {{Action + tech + outcome}}

<!-- ...continue for EVERY remaining project in master_cv.md, most-relevant-first... -->

---

## Education

**{{Institution}}** - {{City, Country}} · {{start - end}}
{{Degree}}
- {{Relevant coursework, or grade / language of instruction}}

**{{Institution}}** - {{City, Country}} · {{start - end}}
{{Degree}}
- {{GPA / language of instruction}}

---

## Certifications

<!-- Keep the ones most relevant to the posting first; all must be real. -->
- {{Certification}} - {{Issuer}}, {{Year}}
- {{Certification}} - {{Issuer}}, {{Year}}
- {{Certification}} - {{Issuer}}, {{Year}}
