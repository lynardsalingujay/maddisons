# Maddisons project context

## Purpose

Maddisons is Lynard Salingujay's personal, local job application assistant for his New Zealand job search. It evaluates job ads against his real background, then generates a tailored CV, cover letter and Obsidian application tracking note. It does not submit applications.

It supports both IT roles (including software engineering and technology business analysis) and non-IT roles such as service station attendant, cleaner and factory worker. The fit check returns `application_type` (`it` or `non_it`), which selects separate CV and cover letter prompts. Non-IT documents emphasise evidenced transferable skills and willingness to learn, retain honest employment history, omit personal projects and developer website links, and use shorter experience descriptions. Never disclose benefit obligations or describe the role as a stopgap. Never assume practical experience, licences, physical abilities, transport or availability.

## Workflow and code map

- `app.py`: Flask server, inline HTML/CSS/JavaScript UI, OpenAI prompts, job URL cleanup and Obsidian note creation.
- `POST /check`: evaluates a pasted description and returns a verdict, matches, gaps and recommendation.
- `POST /save`: uses the reviewed fit check and description to generate note details, CV content and letter content concurrently, then saves outputs.
- `docs.py`: Word document formatting, fixed employment headers and dates, output folder naming and unique filenames.
- `profile.txt`: background summary and constraints used by the prompts.
- `cv_facts.txt`: detailed employer facts, genuine skills, gaps and personal projects. Read this and `profile.txt` before changing application content or prompts.
- `pyproject.toml` and `uv.lock`: Python dependencies managed with uv. Stack: Flask, OpenAI SDK, python-docx and python-dotenv; Python 3.10+.

## Local setup

- Install dependencies with `uv sync`; start locally with `uv run python app.py`.
- The app runs at `http://127.0.0.1:5000` with Flask debug mode in its current entry point.
- `.env` supplies `OPENAI_API_KEY`, required `OBSIDIAN_FOLDER` and `APPLICATIONS_FOLDER`, and optional `OPENAI_MODEL` / `OPENAI_DOC_MODEL`.
- `env.example` currently omits `APPLICATIONS_FOLDER`, although the app requires it.
- Do not print or commit `.env` contents or API keys.
- Real generation uses paid API requests and writes to configured folders outside the repository. Prefer mocked API calls and temporary output directories for verification.

## Application content rules

- Never invent or inflate employment, achievements, tools, metrics or responsibilities. Preserve the fact bank's explicit exclusions.
- Keep professional experience, self-directed projects and current learning clearly distinguished.
- Use natural, plain language and NZ CV conventions. Avoid hype and em/en dashes in generated documents.
- Preserve fixed employer titles and dates in `docs.py` unless Lynard supplies a correction.
- Lynard is an NZ Permanent Resident, based in Rolleston/Christchurch and willing to relocate anywhere in NZ. NZ location is not a fit gap.
- Include personal projects only under the role relevance rules in the existing prompts and fact bank.
- Preserve the existing behavior of creating unique output filenames instead of overwriting documents or notes the user may have edited.
- If background sources conflict, flag the conflict rather than inventing a resolution.

## Working in this repository

- At the beginning of a task, inspect the current code and git status. Preserve unrelated working changes.
- Use this file as persistent project context, then follow the user's new task. Do not assume an earlier suggestion is authorization to implement it.
- Keep this file current when a task materially changes the architecture, workflow or established project rules. Keep task-specific history out of it.
- Run offline tests with `.venv/bin/python -m unittest test_app -v`. They mock AI responses and generate documents in temporary directories to check both application styles and preservation of existing outputs. They do not verify live model writing quality. Do not make live API calls just to inspect the project.

## Review observations to verify before addressing

These were identified by static review and have not been fixed or requested as implementation work:

- AI JSON responses are parsed without schema validation.
- Obsidian YAML front matter interpolates text without proper quoting.
- Rakuten mentoring details conflict: `profile.txt` specifies two juniors; `cv_facts.txt` says no exact number.
