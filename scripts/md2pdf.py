#!/usr/bin/env python3
"""Minimal, dependency-free Markdown -> styled HTML -> PDF (via Chrome headless).

Handles the subset used in our CV/cover-letter files: #/##/### headings, **bold**,
- bullets, --- rules, [text](url) links, and paragraphs. Not a general parser.
"""
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile

# Chrome/Edge headless is the PDF engine (no extra Python deps needed).
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_chrome():
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        p = shutil.which(name)
        if p:
            return p
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    raise FileNotFoundError(
        "No Chrome/Edge found for PDF export — install Chrome or edit CHROME_CANDIDATES."
    )


CHROME = find_chrome()

CSS = """
@page { size: A4; margin: 16mm 18mm; }
* { box-sizing: border-box; }
body { font-family: Calibri, 'Segoe UI', Arial, sans-serif; color: #1a1a1a;
       font-size: 10.6pt; line-height: 1.42; margin: 0; }
h1 { font-size: 21pt; color: #1F3864; margin: 0 0 2px 0; letter-spacing: .3px; }
h2 { font-size: 11.5pt; color: #1F3864; text-transform: uppercase;
     letter-spacing: .6px; margin: 15px 0 5px 0; padding-bottom: 3px;
     border-bottom: 1px solid #bcc4d6; }
h3 { font-size: 10.8pt; margin: 11px 0 2px 0; color: #222; }
p  { margin: 4px 0; }
ul { margin: 4px 0 4px 0; padding-left: 18px; }
li { margin: 2px 0; }
a  { color: #1F3864; text-decoration: none; }
strong { color: #111; }
hr { border: none; border-top: 1px solid #d0d0d0; margin: 10px 0; }
.subtitle { font-size: 11pt; color: #555; font-weight: bold; margin: 0 0 2px 0; }
.contact  { font-size: 9.6pt; color: #444; margin: 0 0 4px 0; }
.letterhead p { margin: 1px 0; }
"""


def inline(text):
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\[(.+?)\]\((.+?)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<em>\1</em>", text)
    return text


def md_to_html(md, title):
    lines = md.split("\n")
    out, in_ul = [], False
    first_h1_done = False
    for i, raw in enumerate(lines):
        line = raw.rstrip()
        if in_ul and not line.lstrip().startswith("- "):
            out.append("</ul>"); in_ul = False
        if not line.strip():
            continue
        if line.startswith("# "):
            out.append(f"<h1>{inline(line[2:])}</h1>")
            # the two lines right after H1 are subtitle + contact (our CV format)
            first_h1_done = True
        elif line.startswith("### "):
            out.append(f"<h3>{inline(line[4:])}</h3>")
        elif line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.strip() == "---":
            out.append("<hr>")
        elif line.lstrip().startswith("- "):
            if not in_ul:
                out.append("<ul>"); in_ul = True
            out.append(f"<li>{inline(line.lstrip()[2:])}</li>")
        else:
            cls = ""
            # style the CV subtitle/contact lines that follow the name
            if first_h1_done and len(out) >= 1 and out[-1].startswith("<h1>"):
                cls = ' class="subtitle"'
            elif first_h1_done and len(out) >= 1 and 'class="subtitle"' in out[-1]:
                cls = ' class="contact"'
            out.append(f"<p{cls}>{inline(line)}</p>")
    if in_ul:
        out.append("</ul>")
    body = "\n".join(out)
    # wrap letterhead (files whose first line is a plain name, not "# ")
    return (f"<!doctype html><html><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
            f"<body>{body}</body></html>")


def convert(md_path, pdf_path):
    with open(md_path, encoding="utf-8") as fh:
        md = fh.read()
    title = os.path.splitext(os.path.basename(pdf_path))[0]
    # Chrome resolves --print-to-pdf relative to its own cwd, so pass absolute paths.
    pdf_path = os.path.abspath(pdf_path)
    html_path = pdf_path.replace(".pdf", ".html")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(md_to_html(md, title))
    # Fresh temp profile: avoids "profile locked" when Chrome is already running,
    # which otherwise makes headless exit 0 without writing the PDF.
    user_data_dir = tempfile.mkdtemp(prefix="md2pdf_chrome_")
    try:
        subprocess.run([CHROME, "--headless=new", "--disable-gpu",
                        f"--user-data-dir={user_data_dir}",
                        "--no-pdf-header-footer",
                        f"--print-to-pdf={pdf_path}", html_path],
                       check=True, capture_output=True)
    finally:
        os.remove(html_path)
        shutil.rmtree(user_data_dir, ignore_errors=True)
    if not os.path.exists(pdf_path):
        raise RuntimeError(f"Chrome exited 0 but no PDF was written to {pdf_path}")
    print(f"wrote {pdf_path} ({os.path.getsize(pdf_path)} bytes)")


if __name__ == "__main__":
    convert(sys.argv[1], sys.argv[2])
