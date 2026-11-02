import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template_string, request
from openai import OpenAI

import docs

load_dotenv()

client = OpenAI()  # reads OPENAI_API_KEY from .env
MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
DOC_MODEL = os.environ.get("OPENAI_DOC_MODEL", MODEL)  # model for CV + cover letter
OBSIDIAN_FOLDER = Path(os.environ["OBSIDIAN_FOLDER"]).expanduser()
APPLICATIONS_FOLDER = Path(os.environ["APPLICATIONS_FOLDER"]).expanduser()
DEFAULT_STATUS = "to-apply"  # change to whatever you want new notes to start as

HERE = Path(__file__).parent
PROFILE = (HERE / "profile.txt").read_text(encoding="utf-8")
FACTS = (HERE / "cv_facts.txt").read_text(encoding="utf-8")

app = Flask(__name__)


# ---------- helpers ----------

def clean_url(url: str) -> str:
    """Strip tracking junk but keep whatever is needed to open the actual job."""
    url = url.strip()
    if not url:
        return ""
    p = urlparse(url)
    host = p.netloc.lower()
    qs = parse_qs(p.query)

    if "linkedin.com" in host:
        # search-results links keep the job id in ?currentJobId=..., so rebuild the direct job link
        job_id = (qs.get("currentJobId") or [None])[0]
        if not job_id:
            m = re.search(r"/jobs/view/(?:[^/?]*-)?(\d+)", p.path)
            job_id = m.group(1) if m else None
        return f"https://www.linkedin.com/jobs/view/{job_id}/" if job_id else url

    if "seek.co" in host:  # Seek puts the job id in the path, so the query string is all tracking
        return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))

    # any other site: only drop well-known tracking params (some sites need ?id=... to open the job)
    junk = {"fbclid", "gclid", "ref", "refid", "trackingid"}
    keep = {k: v for k, v in qs.items() if not k.lower().startswith("utm_") and k.lower() not in junk}
    return urlunparse((p.scheme, p.netloc, p.path, "", urlencode(keep, doseq=True), ""))


def source_name(url: str) -> str:
    host = urlparse(url.strip()).netloc.lower()
    if "linkedin.com" in host:
        return "LinkedIn"
    if "seek.co" in host:
        return "Seek"
    return host.removeprefix("www.") or "Other"


def safe_name(text: str) -> str:
    return re.sub(r'[\\/:*?"<>|#^\[\]]', "", text).strip()


def bullets(items) -> str:
    return "\n".join(f"- {i}" for i in (items or []))


def ask_json(system: str, user: str, model: str = MODEL) -> dict:
    r = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    return json.loads(r.choices[0].message.content)


def attempt(fn):
    """Run fn and return (result, None) or (None, error message)."""
    try:
        return fn(), None
    except Exception as e:
        return None, str(e)


# ---------- call 1: fit check ----------

CHECK_PROMPT = f"""You help Lynard Salingujay, a software engineer job searching in
Christchurch, New Zealand, decide whether a job is worth applying for.
Be honest, plain and direct. No hype. Never stretch his experience to fit the ad.
He is willing to relocate anywhere in New Zealand, so never list location as a gap for an NZ role.
He is also applying for non-IT work and is willing to learn. Assess the actual role's
entry requirements, not just whether it matches his IT career. For roles offering
training or requiring no experience, lack of industry experience alone need not mean
Poor fit. Flag mandatory qualifications and unconfirmed practical requirements honestly.
His completed Bachelor of Science in Computer Science, major in Information Technology,
meets an ideal or preferred bachelor's requirement in Computer Science or a related field.
Do not list that qualification as a gap. Only flag a qualification gap when the ad requires
an additional or different credential that is not in his background.
Do not assume licences, transport, physical capacity, cash handling or shift availability.
IT includes software engineering, IT support and technology-focused business analyst roles.
Non-IT includes service station attendant, cleaner, factory worker, retail and general labour roles.
When relevant, recognize Gentrack work for energy utilities including Genesis Energy and
Mercury, and exposure to Electricity Authority rules, as energy-industry and NZ energy-market
experience. Do not say he has no energy-industry or energy-market background. Describe the
scope accurately as software, utility billing and regulatory exposure, not energy operations.

Return ONLY a JSON object with these keys:
- application_type (one of: "it", "non_it", based on the duties in the ad)
- company (string)
- role (string)
- verdict (one of: "Strong fit", "Reasonable stretch", "Poor fit")
- summary (string, 2-3 sentences on how well he matches overall)
- matches (array of strings, each starting with a short label like "Databases:")
- gaps (array of strings, each starting with a short label)
- recommendation (string, 2-4 sentences: apply or skip, and what the application
  should lead with)

LYNARD'S BACKGROUND (only use what is here):
{PROFILE}
"""


def fit_check(description: str) -> dict:
    check = ask_json(CHECK_PROMPT, description)
    if check.get("application_type") not in {"it", "non_it"}:
        raise ValueError("Could not identify the application type. Please check the job again.")
    return check


# ---------- note details (Obsidian) ----------

NOTE_PROMPT = """You extract facts from a job ad for an application tracking note.
Return ONLY a JSON object with these keys:
- location (string)
- salary (string, e.g. "120k-150k", or "not stated")
- work_type (string, e.g. "full time, hybrid")
- company_and_role (array of short bullet strings: what the company does and its
  size or sector, the team and location, what the person would do, requirements,
  nice-to-haves)
Plain language. Only use facts that are in the ad."""


def build_note(description: str, url: str, check: dict, details: dict) -> tuple[str, str]:
    today = datetime.date.today().isoformat()
    original = "\n".join("> " + line for line in description.strip().splitlines())

    md = f"""---
company: {check.get("company", "")}
role: {check.get("role", "")}
status: {DEFAULT_STATUS}
applied:
status-date:
closing-date:
location: {details.get("location", "")}
salary: {details.get("salary", "")}
work-type: {details.get("work_type", "")}
source: {source_name(url)}
url: {clean_url(url)}
contact:
follow-up:
cv-version:
---

# Company and role

{bullets(details.get("company_and_role"))}

# Where you match

{bullets(check.get("matches"))}

# Gaps to be honest about

{bullets(check.get("gaps"))}

# My take

{check.get("recommendation", "")}

# Log

- {today} added

> [!note]- Original job description
{original}
"""
    month_year = datetime.date.today().strftime("%b %Y")
    name = safe_name(
        f'{check.get("company", "Company")} - {check.get("role", "Role")} ({month_year})'
    )
    return name, md


def save_note(name: str, md: str) -> Path:
    OBSIDIAN_FOLDER.mkdir(parents=True, exist_ok=True)
    path = OBSIDIAN_FOLDER / f"{name}.md"
    n = 2
    while path.exists():  # never overwrite an existing note
        path = OBSIDIAN_FOLDER / f"{name} ({n}).md"
        n += 1
    path.write_text(md, encoding="utf-8")
    return path


# ---------- CV and cover letter content ----------

STYLE_RULES = """Writing rules:
- Natural, plain language. Sounds like a real person, not an AI. No hype words, no "passionate", "thrilled", "leverage", "spearheaded".
- Never use em dashes or en dashes. Use a plain hyphen (-) or rewrite the sentence.
- Use only facts from the fact bank and background below. Never invent employers, numbers, tools or achievements.
- Respect every "never say" rule and every gap. Gaps are never listed as skills.
- Personal projects are self-directed, never company production experience."""

NON_IT_RULES = """This application is for non-IT work. Lynard is willing to learn
the role's tasks and procedures. Use evidence of transferable skills: communicating
with clients and colleagues, following documented procedures, careful record keeping,
solving problems and working in a team. Tie claims to actual background facts.
Do not invent retail, cleaning, factory, fuel handling, till operation, food safety,
manual handling or machinery experience. Developing point-of-sale software is NOT
operating a till or serving retail customers. IT production support is NOT factory work.
Do not assume physical fitness, lifting ability, a driver's licence, a vehicle,
certificates, immediate availability or willingness to work particular shifts.
If the ad requires these and they are unconfirmed, do not claim them.
Never mention government benefits, benefit obligations, applying only to meet a
requirement, or using this job as a stopgap until an IT job comes along. Do not invent
a lifelong interest, career-change story or promise of long-term employment.
Keep the tone respectful and interested in the actual work. Briefly acknowledge the
lack of direct experience and express willingness to learn, without apologising.
Do not lead with seniority, 15+ years of software engineering or technical jargon.
Keep real employment titles and education honest; do not recast IT jobs as retail jobs.
"""

NON_IT_CV_PROMPT = f"""Write a concise NZ CV for Lynard Salingujay for the non-IT
job ad provided. Aim for a short CV of about two pages with plain text bullets.
Return ONLY a JSON object with these keys:
- headline (string: the target role followed by "Applicant", not a claim of experience)
- summary (3 short first-person sentences: applying for this role, relevant transferable
  strengths, willingness to learn; mention NZ Permanent Resident and Christchurch base)
- competencies (array of 4-6 short transferable strengths supported by the fact bank)
- experience (object with keys gentrack, rakuten, ocbc, stanchart, ibm, accenture, ncr;
  each an array of 1 short bullet, except gentrack may have 2. Focus on transferable
  tasks, describe technical work simply, preserve all employment history)
- projects (empty array)
- skills (array of 2-3 objects with label and items, items being a comma-separated
  string; practical transferable skills and basic computer confidence supported by facts,
  no programming language lists or irrelevant technical gaps)

{STYLE_RULES}
{NON_IT_RULES}
BACKGROUND:
{PROFILE}
FACT BANK:
{FACTS}
"""

NON_IT_LETTER_PROMPT = f"""Write a short cover letter for Lynard Salingujay for
the non-IT job ad provided. Return ONLY a JSON object with paragraphs (array of
3-4 strings, 150-220 words total, no greeting or sign-off).
Open with the role and a specific aspect of the advertised work he is willing to do.
Explain transferable skills with one concrete example from his actual work history.
Briefly acknowledge no direct experience in this kind of work, and willingness to
learn through training and follow workplace procedures and safety instructions.
Close with NZ Permanent Resident status and willingness to discuss the role. He is
Christchurch based and willing to relocate within NZ if relevant. Do not mention
remote or hybrid work for an on-site role. Avoid a long list of gaps.

{STYLE_RULES}
{NON_IT_RULES}
BACKGROUND:
{PROFILE}
FACT BANK:
{FACTS}
"""

CV_PROMPT = f"""You write tailored CV content for Lynard Salingujay, a software engineer based in
Christchurch, New Zealand (NZ Permanent Resident, open to on-site, hybrid or remote, willing to relocate
anywhere in New Zealand), for the job ad given.
Use NZ CV conventions. The CV must be ATS friendly: plain text bullets, no tables.

Return ONLY a JSON object with these keys:
- headline (string, up to 3 parts separated by " | ", matched to the role, e.g. "Software Engineer | Python | Enterprise Systems")
- summary (string, 4-5 sentences in first person, natural voice; mention 15+ years, the most relevant strengths for this job, NZ Permanent Resident, Christchurch base and willingness to relocate anywhere in New Zealand)
- competencies (array of 9-12 short strings, most relevant to the job first)
- experience (object with the keys gentrack, rakuten, ocbc, stanchart, ibm, accenture, ncr; each an array of bullet strings.
  Bullet counts: gentrack 5-6, rakuten 4-5, ocbc 2, stanchart 2, ibm 2-3, accenture 1, ncr 2 (3-4 if the job is point-of-sale, retail or hospitality related).
  Reorder and reword to emphasise what this job needs. Start bullets with a verb. One idea per bullet.)
- projects (array of objects with name, link, bullets). Include SkyGuyver, the portfolio site and/or Shellingford ONLY if the ad explicitly wants frontend, full-stack, modern web or AI/LLM work. Otherwise return an empty array. If included, say they are self-directed.
- skills (array of 5-8 objects with label and items, items being one comma-separated string; only genuine skills, most relevant first. If the ad asks for Java Spring or Angular, you may add a label "Currently learning" with just those, otherwise do not mention them)

{STYLE_RULES}

BACKGROUND SUMMARY AND RULES:
{PROFILE}

FACT BANK:
{FACTS}
"""

LETTER_PROMPT = f"""You write a cover letter for Lynard Salingujay, a software engineer based in Christchurch,
New Zealand (NZ Permanent Resident), for the job ad given. He is willing to relocate anywhere in New Zealand.

Return ONLY a JSON object with one key:
- paragraphs (array of 4-5 strings, 250-320 words in total, no greeting and no sign-off)

Structure:
1. Which role he is applying for and one specific reason it interests him, based only on what the ad says.
2. His strongest, most relevant experience, concrete and plain.
3. Honest gap paragraph: name the biggest one or two gaps from the fit check straight out, then say what he has that is closest and how he would close the gap. Do not apologise or oversell.
4. Only if the ad is frontend, full-stack, modern web or AI: the relevant personal project, said plainly as self-directed and not production. Otherwise skip this paragraph.
5. Close: NZ Permanent Resident, currently Christchurch based but willing to relocate anywhere in New Zealand (say it plainly, and if the job is outside Christchurch say he is happy to move for it), open to on-site or hybrid, glad to talk.

Tone: warm, direct, human. Short sentences are fine. Do not sound formal, over-polished or AI-written.

{STYLE_RULES}

BACKGROUND SUMMARY AND RULES:
{PROFILE}

FACT BANK:
{FACTS}
"""


def doc_input(description: str, check: dict) -> str:
    return (
        f"JOB AD:\n{description}\n\n"
        f"FIT CHECK (already reviewed by Lynard, keep the gaps honest):\n{json.dumps(check, indent=2)}"
    )


def make_cv_content(description: str, check: dict) -> dict:
    non_it = check.get("application_type") == "non_it"
    prompt = NON_IT_CV_PROMPT if non_it else CV_PROMPT
    cv = docs.scrub(ask_json(prompt, doc_input(description, check), DOC_MODEL))
    cv["application_type"] = "non_it" if non_it else "it"
    if non_it:
        cv["projects"] = []
    return cv


def make_letter_content(description: str, check: dict) -> dict:
    prompt = NON_IT_LETTER_PROMPT if check.get("application_type") == "non_it" else LETTER_PROMPT
    return docs.scrub(ask_json(prompt, doc_input(description, check), DOC_MODEL))


# ---------- routes ----------

@app.post("/check")
def check_route():
    body = request.get_json()
    description = (body.get("description") or "").strip()
    if not description:
        return jsonify(error="Paste the job description first."), 400
    try:
        return jsonify(fit_check(description))
    except Exception as e:
        return jsonify(error=str(e)), 500


@app.post("/save")
def save_route():
    body = request.get_json()
    description = body["description"]
    url = body.get("url", "")
    check = body["check"]
    company = check.get("company", "Company")
    role = check.get("role", "Role")

    # the three OpenAI calls don't depend on each other, so run them together
    with ThreadPoolExecutor(max_workers=3) as ex:
        futures = {
            "details": ex.submit(ask_json, NOTE_PROMPT, description),
            "cv": ex.submit(make_cv_content, description, check),
            "letter": ex.submit(make_letter_content, description, check),
        }
        results = {k: attempt(f.result) for k, f in futures.items()}

    saved, errors = [], []
    folder = None

    details, err = results["details"]
    if details:
        name, md = build_note(description, url, check, details)
        saved.append({"label": "Obsidian note", "name": save_note(name, md).name})
    else:
        errors.append(f"Note: {err}")

    cv, cv_err = results["cv"]
    letter, letter_err = results["letter"]
    if cv or letter:
        folder = docs.job_folder(APPLICATIONS_FOLDER, company, role)
        suffix = docs.short_role(role)
        if cv:
            path, e = attempt(lambda: docs.unique_path(folder, f"CV_Lynard_Salingujay_{suffix}.docx"))
            _, e = attempt(lambda: docs.render_cv(cv, path))
            if e:
                errors.append(f"CV: {e}")
            else:
                saved.append({"label": "CV", "name": path.name})
        if letter:
            path, e = attempt(lambda: docs.unique_path(folder, f"CoverLetter_Lynard_Salingujay_{suffix}.docx"))
            location = (details or {}).get("location", "")
            _, e = attempt(lambda: docs.render_cover_letter(
                company, location, role, letter.get("paragraphs") or [], path,
                check.get("application_type", "it")))
            if e:
                errors.append(f"Cover letter: {e}")
            else:
                saved.append({"label": "Cover letter", "name": path.name})
    if cv_err:
        errors.append(f"CV: {cv_err}")
    if letter_err:
        errors.append(f"Cover letter: {letter_err}")

    return jsonify(saved=saved, folder=str(folder) if folder else "", errors=errors)


PAGE = """
<!doctype html>
<title>Maddisons</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 820px; margin: 2rem auto; padding: 0 1rem; }
  input, textarea { width: 100%; box-sizing: border-box; font: inherit; padding: .5rem; margin: .25rem 0 1rem; }
  textarea { height: 240px; }
  button { padding: .6rem 1.2rem; font: inherit; cursor: pointer; margin-right: .5rem; }
  .card { border: 1px solid #ccc; border-radius: 8px; padding: 1rem 1.25rem; margin-top: 1rem; }
  .Strong { border-color: #2e7d32; } .Reasonable { border-color: #f9a825; } .Poor { border-color: #c62828; }
  .err { color: #b00020; } .ok { color: #2e7d32; }
  code { background: #eee; padding: 2px 6px; border-radius: 4px; word-break: break-all; }
</style>

<h2>Maddisons</h2>
<p>Paste an IT or non-IT job ad. Non-IT applications focus on transferable skills and willingness to learn.</p>
<label>Job link (optional, Seek or LinkedIn, saved in the note)</label>
<input id="url" placeholder="https://nz.seek.com/job/... or https://www.linkedin.com/jobs/...">
<label>Job description</label>
<textarea id="desc" placeholder="Paste the full job description. Ctrl+Enter to check."></textarea>
<button id="checkBtn">Check fit</button><button id="clearBtn" type="button">Clear</button><span id="status"></span>

<div id="result"></div>

<script>
  const $ = id => document.getElementById(id);
  let lastCheck = null;
  let checkedDescription = null;

  const esc = s => String(s).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
  const li = arr => (arr || []).map(x => `<li>${esc(x)}</li>`).join('');

  async function post(path, data) {
    const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || 'Request failed');
    return j;
  }

  function clearAll() {
    $('result').innerHTML = ''; $('desc').value = ''; $('url').value = '';
    $('status').textContent = ''; $('checkBtn').disabled = false; lastCheck = null; checkedDescription = null;
    $('url').focus();
  }

  async function runCheck() {
    const description = $('desc').value;
    $('checkBtn').disabled = true; $('status').textContent = ' Checking...'; $('result').innerHTML = '';
    try {
      lastCheck = await post('/check', {description});
      checkedDescription = description;
      const cls = lastCheck.verdict.split(' ')[0];
      $('result').innerHTML = `
        <div class="card ${cls}">
          <h3>${esc(lastCheck.company)} - ${esc(lastCheck.role)}</h3>
          <p>Application style: ${lastCheck.application_type === 'non_it' ? 'Non-IT - transferable skills' : 'IT / technology'}</p>
          <p><b>${esc(lastCheck.verdict)}</b>. ${esc(lastCheck.summary)}</p>
          <b>Where you match</b><ul>${li(lastCheck.matches)}</ul>
          <b>Gaps</b><ul>${li(lastCheck.gaps)}</ul>
          <p><b>Recommendation:</b> ${esc(lastCheck.recommendation)}</p>
          <button id="saveBtn">Proceed - save note, CV and cover letter</button>
          <button id="skipBtn">Skip</button>
          <div id="saveStatus"></div>
        </div>`;
      $('saveBtn').onclick = runSave;
      $('skipBtn').onclick = clearAll;
    } catch (e) {
      $('result').innerHTML = `<p class="err">${esc(e.message)}</p>`;
    }
    $('checkBtn').disabled = false; $('status').textContent = '';
  }

  async function runSave() {
    if ($('desc').value !== checkedDescription) {
      $('saveStatus').textContent = 'The description has changed. Check fit again before saving.';
      return;
    }
    $('saveBtn').disabled = true;
    $('saveStatus').innerHTML = '<p>Writing the note, CV and cover letter. This takes about 30 seconds...</p>';
    try {
      const j = await post('/save', {description: checkedDescription, url: $('url').value, check: lastCheck});
      let html = (j.saved || []).map(s => `<p class="ok">Saved ${esc(s.label)}: ${esc(s.name)}</p>`).join('');
      if (j.folder) html += `<p>Folder: <code>${esc(j.folder)}</code></p>`;
      html += (j.errors || []).map(e => `<p class="err">${esc(e)}</p>`).join('');
      $('saveStatus').innerHTML = html;
    } catch (e) {
      $('saveStatus').innerHTML = `<p class="err">${esc(e.message)}</p>`;
      $('saveBtn').disabled = false;
    }
  }

  $('clearBtn').onclick = clearAll;
  $('checkBtn').onclick = runCheck;
  $('desc').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) runCheck(); });
</script>
"""


@app.get("/")
def index():
    return render_template_string(PAGE)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
