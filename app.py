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
His completed qualifications are a Bachelor of Science in Computer Science, major in
Information Technology, and a Master of Information Technology (with Merit), Eastern
Institute of Technology, Auckland. These are formal qualifications, not work-experience
equivalencies. They meet ideal, preferred or required qualifications in Computer Science,
software development, Information Technology or a related field. Do not describe these
qualifications as needing clarification or list them as gaps. Only flag a qualification gap
when the ad requires an additional or different credential, such as a specific accreditation,
licence or subject specialty, that is not in his background.
Do not assume licences, transport, physical capacity, cash handling or shift availability.
Recognize NCR (May 2007 - Dec 2010) as genuine point-of-sale (POS) software experience:
he developed and maintained Java programs for POS systems for EMEA retail customers,
including Aldi. Never claim he has no POS experience. Describe it as older experience,
and only flag a gap if the ad specifically requires recent/current POS experience.
Count Standard Chartered (Nov 2014 - Mar 2016) and OCBC (May 2016 - Feb 2017)
together as over two years of IT support experience. Standard Chartered included Oracle
CRM application support, helpdesk and desktop support, responsibility for the overall
computer system including Active Directory, incident response, monitoring, escalations,
root cause analysis and a 24/7 on-call roster. OCBC included application issues, system
failures, integration problems and root cause analysis. Do not say he lacks helpdesk,
desktop, Active Directory or general IT support experience. Do not invent specific AD
tasks or imply broader infrastructure engineering. If a role requires a specific support
task not established here, identify only that specific gap.
Recognize foundational academic knowledge of IP networking, routing, DHCP and DNS from
Cisco coursework at university. Do not list these knowledge areas as wholly unestablished.
If a role requires professional network administration or practical configuration work,
distinguish that from his coursework-based knowledge and identify only the professional
or hands-on experience gap.
Recognize academic knowledge of cybersecurity fundamentals from his cybersecurity-focused
Master of Information Technology thesis (2020-2021). Do not describe cybersecurity fundamentals
as wholly absent. If a role requires current professional cybersecurity experience, hands-on
security operations or specific practices not established in his background, identify that
specific professional or practical gap while acknowledging his academic foundation.
Recognize that he is very proficient with PowerShell and terminal-based automation. Do not
list lack of PowerShell or general command-line automation as a gap. Do not infer other named
shell languages, specific automation projects, or employer use without evidence. If the role
requires a specific automation platform, enterprise-scale implementation or duty not covered
by this skill, identify only that specific gap.
Recognize his extensive professional experience working in Linux environments throughout
his career. Never list lack of Linux environment experience as a gap. Do not infer a specific
Linux distribution, administration responsibility or specialist Linux duty unless supported
by the job evidence; if required, identify only that specific unconfirmed requirement.
Recognize basic hands-on Terraform experience at Gentrack: he edited existing .tf configuration
files and updated IP addresses in network IP-whitelisting configurations. He also had practical
exposure to AWS environments there. Do not list Terraform as wholly absent. Describe the level
as basic configuration maintenance, not Terraform development, module creation, infrastructure
design, AWS architecture or deployment management. If a role requires those advanced duties,
identify that specific gap.
Recognize extensive professional AWS use at Gentrack and regular professional Docker use. Known
AWS services include EC2 and S3; do not infer other services, AWS architecture or specialist
administration. Docker experience includes creating Dockerfiles and helping establish the
Docker/Vagrant development environment at Rakuten; do not understate containerisation experience
as absent. Gentrack used Jenkins, not GitHub Actions. Recognize Jenkins as CI/CD experience; only
identify GitHub Actions as a specific gap when the role explicitly requires that tool.
Recognize his production incident tracking and management experience using Jira. When an ad
accepts tools "like ServiceNow or Jira," Jira meets the tool requirement; do not list that
requirement as a gap. Only flag ServiceNow as a gap when the ad specifically requires
ServiceNow. Do not claim he has used ServiceNow.
IT includes software engineering, IT support and technology-focused business analyst roles.
Non-IT includes service station attendant, cleaner, factory worker, retail and general labour roles.
Recognize Agile teamwork in both Gentrack and IBM employment. At Gentrack, he contributed
to Agile delivery through sprint planning, reviews, retrospectives, discovery through
deployment and post-release support. At IBM, he worked in an Agile environment as part of
the front-end development team; do not infer particular ceremonies or methods there. Do not
claim limited evidence of recent teamwork in an Agile environment as a gap.
When relevant, recognize Gentrack work for energy utilities including Genesis Energy and
Mercury, and exposure to Electricity Authority rules, as energy-industry and NZ energy-market
experience. Do not say he has no energy-industry or energy-market background. Describe the
scope accurately as direct utility-system and utility-billing software experience, plus
regulatory experience, not energy operations or ownership of regulatory compliance. He
customized software used by energy utilities and worked with Electricity Authority rules
embedded in platform specifications, so he has direct utility experience and exposure to a
regulated environment. Never list "no experience in utilities," "no utility background," or
"no experience in a regulated environment" as a gap. If a role specifically requires water
sector experience, identify only water-sector experience as a gap; do not combine it with
utilities or regulated-environment experience. Before returning gaps, check each claimed
gap against these facts and the full background below.
Recognize his first job in the Philippines as a Computer Programmer for a city government.
This establishes local government work experience. Do not claim a specific city, dates,
systems or duties beyond the known job title and government setting.
For billing roles, recognize Gentrack utility billing for energy providers as direct billing
systems experience and relevant adjacent experience for telecommunications billing. Do not
say he lacks billing experience. If the role specifically requires telecommunications
billing concepts or telecom-domain experience, any gap must be limited to that telco-specific
experience and balanced with his electricity utility billing background.
Recognize extensive relational database and SQL experience, including Oracle and SQL used
most recently at Gentrack and database work across his career. Never list no Oracle, no
relational database, or no SQL experience as a gap. Distinguish a genuinely required
database product or specialty from these established skills.
Recognize professional JavaScript experience from IBM Product Configurator. TypeScript is
also genuine experience through personal projects, but not commercial/professional work.
Do not say he has no TypeScript experience or no JavaScript experience. If the ad requires
commercial TypeScript, identify that specific professional-experience gap while noting his
personal TypeScript project experience and professional JavaScript background. Perl is not
listed in his experience; if specifically required, identify the Perl gap accurately.
Recognize AI/LLM, retrieval-augmented generation (RAG), embeddings, pgvector and MCP
integration experience through self-directed projects only. SkyGuyver includes an n8n MCP
server integration; Chat Journal Assistant uses embeddings and pgvector search in a RAG
pipeline over personal Obsidian entries; Shellingford uses an n8n workflow for voice-journal
transcription, grammar cleanup, tagging and filing. Do not claim commercial AI/LLM system
development, RAG pipeline development or MCP integration, or describe these personal projects
as company production. Gentrack included use of Amazon Q as a development aid, not AI system
engineering. Do not state that he has no AI/LLM, RAG or MCP experience in absolute terms. If
the ad requires commercial AI system development, identify that specific gap while
acknowledging the relevant personal projects.
Recognize his experience in fast-paced, high-volume banking office environments. Standard
Chartered included BAU incident response, monitoring, escalations, on-call support, and
maintaining process documentation and change-impact records for risk and audit. OCBC included
application support, batch data correction, and maintaining a correspondence system. Do not
say he lacks fast-paced office-environment experience. This does not make him a formal office
administrator; only identify specific administration duties as gaps when the ad requires
them and they are not supported by his background.
Recognize his proficient use of Microsoft Office applications throughout his career. Do not
list lack of Microsoft Office proficiency or lack of explicit mention as a gap. Distinguish
Office end-user applications from Microsoft 365 administration, Intune, or Entra ID, which
are not established skills. Do not infer advanced expertise in a specific Office app unless
the ad and background support it.
Recognize full-stack-relevant professional software development across backend development,
APIs, relational databases, frontend technologies, and application integration. Evidence
includes Python backend and Odoo ERP customization at Rakuten Trade; Gentrack platform
customization, APIs, Oracle and SQL; Java POS development and web services at NCR; and
frontend JavaScript work at IBM. Do not automatically list Full-Stack Development as a gap.
Recognize more than 3 years of cumulative professional full-stack-relevant experience across
these roles. Assess it cumulatively across the professional work history; never list Full-Stack
Experience as a gap just because relevant work spans different roles or was not under a
"Full-Stack Developer" title. Describe it as cumulative experience across roles, without
claiming it was continuous in a single position. Keep self-directed projects separate from
professional experience.
Recognize Odoo ERP experience at Rakuten Trade: he customized and configured the ERP with
Python backend scripting to meet the online equity trading business's requirements. Do not
list ERP Systems as a blanket gap, and do not claim broad ERP expertise, Odoo module
development, or experience administering or implementing other ERP systems.
Retain manufacturing environments as a genuine gap when required: there is no confirmed
direct manufacturing work experience. Do not treat NCR's POS development or other software
work as manufacturing experience.
Recognize significant professional production software experience from four years at
Gentrack, maintaining and enhancing business-critical utility billing software for clients
including Genesis Energy and Mercury. His work included application development, BAU support,
debugging, testing, production issue investigation and resolution, APIs, integrations, and
Oracle/SQL database work. Never list lack of production software system experience as a gap.
Keep this distinct from manufacturing production systems, factory-floor systems or MES
experience, which are not confirmed; a specific manufacturing-environment requirement may
remain a gap.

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
- Use New Zealand English spelling and vocabulary throughout. Proofread every word before returning the CV or letter and change American forms to New Zealand forms, including -ise/-isation, -our, -re and doubled consonants where applicable (for example, organisation, customise, recognise, colour, centre, travelled and labelled). Prefer local terms such as "CV" and "mobile phone" over "résumé" and "cell phone" when relevant.
- Use "programme" for a course or organised activity, but retain "program" for software/code. Use "licence" as a noun and "license" as a verb; use "practice" as a noun and "practise" as a verb.
- Preserve official employer names, job titles, product names and technical identifiers exactly.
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
Keep the tone respectful and interested in the actual work. When the ad calls for
experience he lacks, name the specific task or sector gap and express willingness to
learn, without apologising. Do not broadly deny experience in a field where he has
relevant direct exposure.
Do not lead with seniority, 15+ years of software engineering or technical jargon.
Keep real employment titles and education honest; do not recast IT jobs as retail jobs.
For office or administration roles, present his banking support work as experience in
fast-paced professional office environments, supported by incident handling, process
documentation, change-impact records, data correction, and correspondence-system support.
He is proficient with Microsoft Office applications. Do not claim a formal office
administrator, reception, or scheduling role unless supported by the facts.
For utility-related roles, recognize Gentrack as direct experience with utility systems:
he customized utility billing software for NZ and Australian energy utilities, including
Genesis Energy and Mercury. Do not say he has no direct experience with utilities or
utility systems. For water-sector roles, it is accurate to say he has no direct water-sector
experience, while making clear that his utility systems experience is in energy billing
software, not water operations or water-sector work.
For local government roles, recognize his earlier Computer Programmer work for a city
government in the Philippines. Do not invent the city, dates, systems or duties.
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

Location: Treat Selwyn District (including Rolleston) and Christchurch as his local area.
For jobs in that area, describe him as locally based if relevant and do not mention
relocation or willingness to relocate. For jobs clearly outside that area, mention that
he is willing to relocate within New Zealand. If the job location is unclear, do not imply
that relocation is needed.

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
If the role calls for experience he lacks, briefly name the specific task or sector gap.
Express willingness to learn through training and follow workplace procedures and safety
instructions, without broadly denying relevant experience in the wider field.
If the role is in the water sector, limit any experience gap to water-sector work. Do not
say he lacks utility experience: he directly customized Gentrack utility billing software
for energy utilities. Describe that as utility-system/software exposure, not water
operations or hands-on utility field work, and connect it to the role only where relevant.
Close with NZ Permanent Resident status and willingness to discuss the role. Treat Selwyn
District (including Rolleston) and Christchurch as local: for jobs there, state his local
base if relevant and do not mention relocation. For jobs clearly outside that area, mention
he is willing to relocate within NZ. If the location is unclear, do not imply relocation is
needed. Do not mention remote or hybrid work for an on-site role. Avoid a long list of gaps.

{STYLE_RULES}
{NON_IT_RULES}
BACKGROUND:
{PROFILE}
FACT BANK:
{FACTS}
"""

CV_PROMPT = f"""You write tailored CV content for Lynard Salingujay, a software engineer based in
Rolleston, Christchurch, New Zealand (NZ Permanent Resident, open to on-site, hybrid or remote),
for the job ad given.
Use NZ CV conventions. The CV must be ATS friendly: plain text bullets, no tables.

Return ONLY a JSON object with these keys:
- headline (string, up to 3 parts separated by " | ", matched to the role. For software engineering and full-stack roles, use the preferred positioning "Senior Software Engineer | Full-Stack & Enterprise Application Development", adapting a section only when the specific role clearly calls for a more relevant specialism)
- summary (string, 4-5 sentences in first person, natural voice; for software engineering roles, present 15+ years across software engineering and systems support, his relevant frontend/backend/API/database experience, and his enterprise production software background. For full-stack roles, identify more than 3 years of cumulative professional full-stack-relevant experience across roles and make clear it is cumulative across roles, not 15+ years of full-stack work or a single full-stack position. For AI roles, distinguish AI/LLM, RAG and MCP work as self-directed project experience, not commercial system development. When relevant, distinguish modern React/TypeScript skills as self-directed project experience. Mention NZ Permanent Resident and location appropriately: for jobs in Selwyn District, including Rolleston, or Christchurch, say he is locally based and do not mention relocation; for jobs clearly outside that area, say he is willing to relocate within New Zealand)
- competencies (array of 9-12 short strings, most relevant to the job first)
- experience (object with the keys gentrack, rakuten, ocbc, stanchart, ibm, accenture, ncr; each an array of bullet strings.
  Bullet counts: gentrack 5-6, rakuten 4-5, ocbc 2, stanchart 2, ibm 2-3, accenture 1, ncr 2 (3-4 if the job is point-of-sale, retail or hospitality related).
  Reorder and reword to emphasise what this job needs. Start bullets with a verb. One idea per bullet.)
- projects (array of objects with name, link, bullets). Include the relevant subset of SkyGuyver, Chat Journal Assistant, Shellingford and the portfolio site ONLY if the ad explicitly wants frontend, full-stack, modern web or AI/LLM work; order them by relevance. Otherwise return an empty array. If included, state they are self-directed and not commercial production. Do not invent project links; omit a link when none is provided.
- skills (array of 5-8 objects with label and items, items being one comma-separated string; only genuine skills, most relevant first. Label commercial technologies under "Professional experience" categories and keep TypeScript, React, Next.js, Vite, Tailwind CSS, Supabase, n8n, LLM APIs, VAPI, Stripe, Swift, RAG, embeddings, pgvector, Telegram and MCP integration under clearly labelled self-directed project experience. List AWS as extensive professional use at Gentrack, with confirmed services limited to EC2/S3; list Docker as regular professional use; list Terraform only when relevant and scoped as basic hands-on editing of existing configuration files. Python may remain under professional experience because it is established professionally, while project descriptions may also identify its project use. Do not present project skills as commercial experience. Do not list GitHub Actions as a skill. Do not list Node.js, Spring Boot, Angular, Kubernetes, C#/.NET or GraphQL as established professional skills. If the ad asks for Java Spring or Angular, you may add a label "Currently learning" with just those, otherwise do not mention them)

{STYLE_RULES}

When relevant, include NCR's POS software development and maintenance as POS experience,
identifying it as older (2007-2010). For IT support roles, present Standard Chartered and
OCBC together as over two years of IT support. Include Standard Chartered helpdesk and
desktop support and responsibility for the overall computer system including Active Directory.
Do not invent specific AD tasks or imply broader infrastructure engineering. For networking
roles, describe IP networking, routing, DHCP and DNS as foundational knowledge from university
Cisco coursework, not professional network administration experience.
For version control competencies or skills, use wording such as "Version control (Git,
GitHub, Bitbucket, GitLab)" when relevant. Do not list Azure DevOps; he has no hands-on
experience with it.
For cybersecurity roles, include cybersecurity fundamentals from his Master's thesis in
relevant skills and refer to the thesis in education. Describe this as academic knowledge,
not professional cybersecurity experience or hands-on security operations; keep any gap
specific to current practical work or requirements not established by the thesis.
For automation roles, include PowerShell and terminal-based automation in relevant skills.
He is very proficient with PowerShell. Do not invent specific scripts, projects, employer
use or other shell languages.
For roles where operating systems or Linux are relevant, include his extensive professional
experience working in Linux environments in the skills. Do not infer specific distributions
or Linux administration duties that are not established by the background.
For roles involving infrastructure, cloud, DevOps, systems support or IT operations, describe
AWS as extensive professional use at Gentrack, with specific confirmed familiarity including
EC2 and S3; do not invent services or architecture. Include Docker as regular professional
containerisation experience, supported by Dockerfile and development-environment work. Include
Terraform only as basic hands-on configuration maintenance. A concise Gentrack bullet may say:
"Performed minor Terraform configuration updates, including modifying IP addresses for network
whitelisting as part of infrastructure and environment support." For CI/CD, recognise Gentrack's
Jenkins experience; mention no GitHub Actions experience only when that tool is explicitly
required. Do not include these cloud/container tools in unrelated applications.
For roles where Agile delivery or cross-team collaboration is relevant, include his Agile
team experience under Gentrack and IBM employment. Gentrack evidence includes sprint planning,
reviews, retrospectives, discovery through deployment and post-release support. IBM evidence
is working in an Agile environment as part of the front-end development team; do not invent
specific IBM ceremonies or methods.
For utility-related roles, present Gentrack as direct utility-system experience through
customizing utility billing software for NZ and Australian energy utilities. Do not repeat
a broad gap claiming no direct experience with utilities or utility systems. If the role is
specifically in water, identify only water-sector experience as a gap; do not imply water
operations, field work or water-specific experience.
For local government roles, mention in the summary his earlier Computer Programmer work for a
city government in the Philippines. Do not invent its name, dates, systems or duties.
For relevant IT roles, show Gentrack utility billing as relevant adjacent experience to
telecommunications billing, without claiming telecom-specific billing experience. Present
Oracle and SQL as established skills, JavaScript as professional experience, and TypeScript
as personal-project experience only. Do not repeat a fit-check gap that denies those facts;
keep gaps specific to telecom billing, commercial TypeScript or Perl where required.
For full-stack roles, draw on his professional backend, API, database, frontend and
integration work across employers. Present it as more than 3 years of cumulative professional
full-stack-relevant experience across roles, without implying one continuous position. Do not
repeat a fit-check gap about lacking 3+ years of continuous full-stack experience. Describe
the cumulative experience positively in the CV headline, summary, competencies and relevant
employment bullets. Keep self-directed project experience separate from commercial work.
For AI/LLM roles, use relevant evidence from SkyGuyver, Chat Journal Assistant and Shellingford:
MCP tool integration, RAG with embeddings and pgvector, and multi-step n8n workflows for
voice-journal processing. Clearly label these as personal projects. If commercial AI
system development is explicitly required, name that commercial-experience gap without
implying he has no AI/LLM, RAG or MCP experience at all. Amazon Q use at Gentrack was use of
an AI development aid, not commercial AI system engineering. Keep project skills in the
self-directed skills group.
If professional AI-tool usage is relevant, Amazon Q may be described as a development aid
used at Gentrack; do not present this as AI system design or development.
Describe Odoo ERP customization at Rakuten Trade as Python configuration and backend work for an
online equity trading business, not broad ERP expertise or Odoo module development. Do not
repeat a blanket Full-Stack Development or ERP Systems gap; keep any gap specific to an
unsupported technology, ERP product or responsibility. Describe Gentrack as
significant business-critical production software experience; do not repeat a blanket
Production Software gap. Keep manufacturing production systems as a separate gap if required.
Location: Treat Selwyn District (including Rolleston) and Christchurch as his local area.
For jobs in that area, do not mention relocation or willingness to relocate. For jobs clearly
outside that area, mention willingness to relocate within New Zealand. If the job location
is unclear, do not imply that relocation is needed.

BACKGROUND SUMMARY AND RULES:
{PROFILE}

FACT BANK:
{FACTS}
"""

LETTER_PROMPT = f"""You write a cover letter for Lynard Salingujay, a software engineer based in Rolleston,
Christchurch, New Zealand (NZ Permanent Resident), for the job ad given.

Return ONLY a JSON object with one key:
- paragraphs (array of 4-5 strings, 250-320 words in total, no greeting and no sign-off)

Structure:
1. Which role he is applying for and one specific reason it interests him, based only on what the ad says.
2. His strongest, most relevant experience, concrete and plain. For full-stack roles, present
   more than 3 years of cumulative professional full-stack-relevant experience across roles,
   with examples from backend, APIs, databases, frontend technologies and integrations.
3. Honest gap paragraph: name the biggest one or two gaps from the fit check straight out, then say what he has that is closest and how he would close the gap. Do not apologise or oversell.
4. Only if the ad is frontend, full-stack, modern web or AI: describe the most relevant personal project or projects plainly as self-directed, not commercial production. For AI roles, select examples that match the ad, such as MCP integration in SkyGuyver, RAG retrieval in Chat Journal Assistant, or the n8n voice-journal workflow in Shellingford. Otherwise skip this paragraph.
5. Close: mention NZ Permanent Resident status and that he is glad to talk. Treat Selwyn District (including Rolleston) and Christchurch as his local area: for jobs there, say he is locally based if useful and do not mention relocation. For jobs clearly outside that area, say he is willing to relocate within New Zealand. If the job location is unclear, do not imply relocation is needed. Mention openness to on-site or hybrid work when appropriate.

Tone: warm, direct, human. Short sentences are fine. Do not sound formal, over-polished or AI-written.

When relevant, describe NCR as POS software development and maintenance experience
(2007-2010). For IT support roles, describe Standard Chartered and OCBC together as over
two years of IT support, including Standard Chartered helpdesk and desktop support and
responsibility for the overall computer system including Active Directory. Do not invent
specific AD tasks or imply broader infrastructure engineering. Do not repeat a fit-check gap
claiming no helpdesk, desktop, Active Directory or general IT support experience. For
networking roles, describe IP networking, routing, DHCP and DNS as foundational knowledge
from university Cisco coursework, not professional network administration experience.
For cybersecurity roles, describe cybersecurity fundamentals from his Master's thesis as
academic knowledge and, where relevant, use it as the closest related background in the gap
paragraph. Do not present it as professional cybersecurity experience or hands-on security
operations; keep any gap specific to current practical work or requirements not established
by the thesis.
For automation roles, describe him as very proficient with PowerShell and terminal-based
automation. Do not invent specific scripts, projects, employer use or other shell languages.
For utility-related roles, describe Gentrack as direct utility-system experience: he
customized utility billing software for NZ and Australian energy utilities. Do not say he
has no direct experience with utilities or utility systems. If the role is specifically in
water, distinguish a lack of water-sector experience from his utility billing software
experience, and do not imply water operations or field experience.
For local government roles, mention his earlier Computer Programmer work for a city government
in the Philippines without inventing its name, dates, systems or duties.
For relevant IT roles, describe Gentrack utility billing as relevant adjacent experience to
telecommunications billing, without claiming telecom-specific billing experience. Present
Oracle and SQL as established skills, JavaScript as professional experience, and TypeScript
as personal-project experience only. Do not repeat a fit-check gap that denies those facts;
keep gaps specific to telecom billing, commercial TypeScript or Perl where required.
For full-stack roles, draw on his professional backend, API, database, frontend and
integration work across employers. Present it as more than 3 years of cumulative professional
full-stack-relevant experience across roles, without implying one continuous position. Do not
repeat a fit-check gap about lacking 3+ years of continuous full-stack experience. Describe
the cumulative experience positively in the strongest-experience paragraph. Keep self-directed
project experience separate from commercial work. Describe Odoo ERP customization at Rakuten
Trade as Python configuration and backend work for an
online equity trading business, not broad ERP expertise or Odoo module development. Do not
repeat a blanket Full-Stack Development or ERP Systems gap; keep any gap specific to an
unsupported technology, ERP product or responsibility. Describe Gentrack as
significant business-critical production software experience; do not repeat a blanket
Production Software gap. Keep manufacturing production systems as a separate gap if required.
For AI/LLM roles, select the personal project evidence most relevant to the ad: SkyGuyver's
n8n MCP server integration, Chat Journal Assistant's RAG pipeline using embeddings and pgvector
search over personal Obsidian entries, or Shellingford's multi-step n8n voice-journal workflow.
Clearly describe this work as self-directed, not commercial production. If commercial AI
system development is explicitly required, state that specific gap and identify the personal
projects as related experience; do not make a blanket claim that he has no AI/LLM, RAG or MCP
experience. Amazon Q at Gentrack was used as a development aid, not to build AI systems.
If relevant, mention Amazon Q as a professional development aid, keeping it distinct from
commercial AI system engineering.
For cover letters requiring or preferring AWS/cloud infrastructure, Docker/containerisation,
DevOps, systems administration or Infrastructure as Code, mention extensive AWS use at Gentrack,
regular professional Docker use, and basic Terraform configuration maintenance as relevant.
Connect these to his broader production support and troubleshooting background. Specific AWS
services confirmed are EC2 and S3; do not invent other services or architecture. Terraform work
was editing existing .tf files and updating IP whitelist addresses; do not claim module creation,
infrastructure design or deployment management. Recognise Jenkins as the CI/CD tool used at
Gentrack. If GitHub Actions is explicitly required, state that he has not used it and relate his
Jenkins experience without claiming equivalence. Do not mention these tools in unrelated letters.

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
