"""Builds the CV and cover letter .docx files and the folder structure for them."""
import datetime
import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

NAME = "Lynard Salingujay"
CONTACT = (
    "Christchurch, New Zealand | 0273003519 | lynardsalingujay@icloud.com | "
    "github.com/lynardsalingujay | lynardsalingujay.com"
)

# Fixed job headers so dates, titles and employers can never drift.
# (key, title, company, location, dates, one-line employer blurb)
JOBS = [
    ("gentrack", "Software Engineer", "Gentrack Ltd",
     "Auckland / Christchurch, New Zealand", "March 2022 - April 2026",
     "Gentrack builds software that helps utility companies manage regulatory compliance, "
     "customer data and billing operations in NZ and Australia."),
    ("rakuten", "Senior Java Developer", "Rakuten Trade Sdn. Bhd.",
     "Kuala Lumpur, Malaysia", "January 2017 - May 2019",
     "Rakuten Trade is an online equity trading platform in Malaysia. Backend work was mainly "
     "Python, around an Odoo ERP core with integrations into trading and settlement operations."),
    ("ocbc", "IT Specialist", "OCBC Bank",
     "Kuala Lumpur, Malaysia", "May 2016 - February 2017", ""),
    ("stanchart", "Support Analyst", "Standard Chartered Bank",
     "Kuala Lumpur, Malaysia", "November 2014 - March 2016", ""),
    ("ibm", "IT Specialist", "IBM Philippines Inc.",
     "Cebu City, Philippines", "May 2011 - September 2014", ""),
    ("accenture", "Software Engineer", "Accenture Inc.",
     "Cebu City, Philippines", "January 2011 - May 2011", ""),
    ("ncr", "Development Software Engineer", "NCR Inc.",
     "Cebu City, Philippines", "May 2007 - December 2010",
     "Point-of-sale software for European (EMEA) retail customers, including Aldi."),
]

RELOCATION_NOTE = (
    "Relocated to New Zealand with family in July 2019. Completed Master of IT at Eastern "
    "Institute of Technology, Auckland (2020-2021) before joining Gentrack in early 2022."
)


# ---------- text helpers ----------

def scrub(x):
    """Seek rejects em/en dashes, so replace them with a plain hyphen everywhere."""
    if isinstance(x, str):
        return x.replace("\u2014", "-").replace("\u2013", "-")
    if isinstance(x, list):
        return [scrub(i) for i in x]
    if isinstance(x, dict):
        return {k: scrub(v) for k, v in x.items()}
    return x


def slug(text: str, limit: int = 60) -> str:
    text = text.lower().replace("&", "and")
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:limit].strip("-") or "unknown"


def short_role(role: str) -> str:
    words = re.sub(r"[^A-Za-z0-9]+", " ", role).split()[:6]
    return "_".join(words) or "Role"


# ---------- folders ----------

def job_folder(base: Path, company: str, role: str) -> Path:
    today = datetime.date.today()
    job = f"{slug(role)}({today.strftime('%b').lower()}-{today.year})"
    folder = base / slug(company) / job
    folder.mkdir(parents=True, exist_ok=True)  # creates company + job folders if missing
    return folder


def unique_path(folder: Path, filename: str) -> Path:
    path = folder / filename
    stem, suffix, n = path.stem, path.suffix, 2
    while path.exists():  # never overwrite a file you may have edited
        path = folder / f"{stem}_{n}{suffix}"
        n += 1
    return path


# ---------- docx helpers ----------

def new_doc() -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)  # A4
    sec.left_margin = sec.right_margin = Cm(2.0)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
    normal.paragraph_format.space_after = Pt(3)
    return doc


def add_text(doc, text="", bold=False, italic=False, size=None, after=None, align=None):
    p = doc.add_paragraph()
    if text:
        r = p.add_run(text)
        r.bold, r.italic = bold, italic
        if size:
            r.font.size = Pt(size)
    if after is not None:
        p.paragraph_format.space_after = Pt(after)
    if align is not None:
        p.alignment = align
    return p


def add_heading(doc, text):
    p = doc.add_paragraph()
    # border first, so python-docx inserts spacing in the correct XML order afterwards
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "808080")):
        bottom.set(qn(k), v)
    borders.append(bottom)
    p._p.get_or_add_pPr().append(borders)
    r = p.add_run(text.upper())
    r.bold = True
    r.font.size = Pt(11)
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    return p


def add_bullet(doc, text):
    p = doc.add_paragraph(style="List Bullet")
    p.add_run(text)
    p.paragraph_format.space_after = Pt(2)
    return p


def add_label_line(doc, label, text):
    p = doc.add_paragraph()
    p.add_run(f"{label}:  ").bold = True
    p.add_run(text)
    p.paragraph_format.space_after = Pt(2)
    return p


# ---------- CV ----------

def render_cv(cv: dict, path: Path) -> None:
    doc = new_doc()
    non_it = cv.get("application_type") == "non_it"
    add_text(doc, NAME, bold=True, size=18, after=0)
    add_text(doc, cv.get("headline", ""), size=11, after=2)
    contact = CONTACT.split(" | github.com", 1)[0] if non_it else CONTACT
    add_text(doc, contact, size=9, after=4)

    add_heading(doc, "Professional Summary")
    add_text(doc, cv.get("summary", ""))

    add_heading(doc, "Core Competencies")
    comps = cv.get("competencies") or []
    for i in range(0, len(comps), 3):
        add_text(doc, "   |   ".join(comps[i:i + 3]), after=1)

    add_heading(doc, "Professional Experience")
    experience = cv.get("experience") or {}
    for key, title, company, location, dates, blurb in JOBS:
        bullets = experience.get(key) or []
        if not bullets:
            continue
        p = doc.add_paragraph()
        p.add_run(f"{title}  -  {company}").bold = True
        p.add_run(f"     {location}  |  {dates}")
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(1)
        p.paragraph_format.keep_with_next = True
        if blurb and not non_it:
            add_text(doc, blurb, italic=True, after=2)
        for b in bullets:
            add_bullet(doc, b)
    add_text(doc, RELOCATION_NOTE, italic=True, after=2).paragraph_format.space_before = Pt(6)

    projects = cv.get("projects") or []
    if projects and not non_it:
        add_heading(doc, "Personal Projects (self-directed, not company production)")
        for proj in projects:
            p = doc.add_paragraph()
            p.add_run(proj.get("name", "")).bold = True
            if proj.get("link"):
                p.add_run(f"   |   {proj['link']}")
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.keep_with_next = True
            for b in proj.get("bullets") or []:
                add_bullet(doc, b)

    add_heading(doc, "Education")
    add_text(doc, "Master of Information Technology (with Merit)  -  Eastern Institute of "
                  "Technology, Auckland, New Zealand  (2020-2021)", after=1)
    add_text(doc, "Bachelor of Science in Computer Science, major in Information Technology  -  "
                  "University of Cebu, Philippines", after=1)

    add_heading(doc, "Additional Skills" if non_it else "Technical Skills")
    for group in cv.get("skills") or []:
        add_label_line(doc, group.get("label", ""), group.get("items", ""))

    doc.save(path)


# ---------- cover letter ----------

def render_cover_letter(company: str, location: str, role: str, paragraphs: list, path: Path,
                        application_type: str = "it") -> None:
    doc = new_doc()
    today = datetime.date.today()
    add_text(doc, NAME, bold=True, size=14, after=0)
    contact = CONTACT.split(" | github.com", 1)[0] if application_type == "non_it" else CONTACT
    add_text(doc, contact, size=9.5, after=10)
    add_text(doc, f"{today.day} {today.strftime('%B %Y')}", after=10)
    add_text(doc, "Hiring Team", bold=True, after=0)
    add_text(doc, company, after=0)
    if location:
        add_text(doc, location, after=10)
    else:
        add_text(doc, "", after=6)
    add_text(doc, f"Re: {role}", bold=True, after=8)
    add_text(doc, "Dear Hiring Team,", after=8)
    for para in paragraphs:
        add_text(doc, para, after=8)
    add_text(doc, "Kind regards,", after=2)
    add_text(doc, NAME, bold=True, after=0)
    doc.save(path)
