<!--
  ============================================================================
  COVER LETTER TEMPLATE  -  the structure EVERY tailored cover_letter.md follows.
  ============================================================================
  The TAILOR step fills this in per job. Like the CV template, it fixes the SHAPE
  (sender → recipient → date → Betreff → salutation → 3 body paras → closing);
  only the wording changes, and every claim must trace to assets/profile/master_cv.md.

  HOW TO USE
  1. Copy this structure into applications/<id>/cover_letter.md.
  2. Replace every {{PLACEHOLDER}} with real, tailored content.
  3. DELETE every <!-- comment --> line. The finished file must contain NO
     comments and NO {{...}} (md2pdf.py would render them as literal text).
  4. Keep the body to ~180-250 words / 3 short paragraphs - ONE page.

  LANGUAGE (check profile.yaml -> constraints.german_level before writing)
  • German below B2 → DEFAULT TO ENGLISH. Many DACH employers accept English
    applications, especially international teams.
  • If the posting is English / "English is our working language" → English, no caveat.
  • If the posting EXPLICITLY requires German (e.g. "verhandlungssicheres Deutsch",
    "sehr gute Deutschkenntnisse", "Deutsch mind. C1") and the candidate is below
    that level: still draft in English AND flag to the user that (a) a German
    version is needed and (b) the German-level requirement may be a genuine
    blocker. NEVER machine-write fluent German the candidate can't back up.
  • German B2 or better → write in the posting's language.

  RULES (from references/german_cv.md - do not break)
  • Name the company and, if the posting names a recruiter, address them by name.
  • Betreff (subject) mirrors the EXACT job title + any reference number. No "Re:".
  • Recipient street/postal line: include ONLY if the posting gives it. Never invent
    an address - company name + city is fine when the address is unknown.
  • Body = 3 paragraphs: (1) why THIS company/role, showing you read the posting;
    (2) 1-2 real jobs/projects/skills mapped to their needs; (3) availability + honest
    language levels + a confident interview request.
  • State the candidate's REAL levels plainly, taken from profile.yaml ->
    constraints (english, german_level). Never imply fluency they lack.
  • DASHES: never use an em-dash (like the long dash) or en-dash; always a plain hyphen (-).
  • Date in European format TT.MM.JJJJ (e.g. 08.07.2026).

  md2pdf NOTE: this letter has NO "# " heading - it renders as plain paragraphs,
  which is correct for a letter. Keep **bold** only on the Betreff line.
-->

{{FULL_NAME}}
{{CITY, COUNTRY}}
{{EMAIL}} · {{PHONE}}

{{COMPANY_NAME}}
<!-- optional recipient address lines - include ONLY if the posting provides them: -->
{{STREET}}
{{POSTCODE CITY}}

{{SENDER_CITY}}, {{TT.MM.JJJJ}}

**{{Application for <EXACT JOB TITLE> (Ref. <REF NUMBER IF ANY>)}}**

{{Dear <Ms/Mr Name>, - or "Dear Hiring Team," / "Sehr geehrte Damen und Herren," if no name is given}}

{{PARAGRAPH 1 - why this company and role specifically. Name the company, show you
read the posting, and state who you are in one line (degree + current grade, from
assets/profile/master_cv.md) and what you'd bring.}}

{{PARAGRAPH 2 - map 1-2 REAL jobs/projects/skills from master_cv.md to their actual
tasks. Be concrete (name the project, the tech, the outcome), not generic. If a
must-have is genuinely missing, address it honestly rather than papering over it.}}

{{PARAGRAPH 3 - availability (from profile.yaml -> availability: type, hours during
term, earliest_start), language levels honestly and in the SAME phrasing as the CV's
Languages line, and a confident line requesting an interview.}}

{{Kind regards, - or "Mit freundlichen Grüßen," for a German-addressed letter}}
{{FULL_NAME}}
