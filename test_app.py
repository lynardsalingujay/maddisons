"""Offline checks: no API requests and all generated files stay in temporary folders."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document

with patch.dict(os.environ, {
    "OPENAI_API_KEY": "offline-test-key",
    "OBSIDIAN_FOLDER": "/tmp/maddisons-test-unused",
    "APPLICATIONS_FOLDER": "/tmp/maddisons-test-unused",
}):
    import app


class ApplicationTests(unittest.TestCase):
    def test_fit_check_recognizes_jira_incident_experience_without_claiming_servicenow(self):
        self.assertIn("Used Jira to track and manage production incidents", app.PROFILE)
        self.assertIn("used Jira to track and manage incidents", app.FACTS)
        self.assertIn('"like ServiceNow or Jira," Jira meets the tool requirement', app.CHECK_PROMPT)
        self.assertIn("Only flag ServiceNow as a gap when the ad specifically requires", app.CHECK_PROMPT)
        self.assertIn("ServiceNow", app.FACTS)

    def test_fit_check_prompt_recognizes_gentrack_energy_experience(self):
        self.assertIn("Gentrack work for energy utilities", app.CHECK_PROMPT)
        self.assertIn("Electricity Authority rules", app.CHECK_PROMPT)
        self.assertIn("Do not say he has no energy-industry or energy-market background", app.CHECK_PROMPT)

    def test_terraform_is_scoped_as_basic_gentrack_experience(self):
        self.assertEqual(app.docs.JOBS[0][1], "Intermediate Software Engineer")
        self.assertIn("updating IP addresses in network IP-whitelisting configurations", app.FACTS)
        self.assertIn("basic Terraform configuration maintenance at Gentrack", app.FACTS)
        self.assertIn("Do not list Terraform as wholly absent", app.CHECK_PROMPT)
        self.assertIn("module creation, infrastructure", app.CHECK_PROMPT)
        self.assertIn("Terraform only as basic hands-on configuration maintenance", app.CV_PROMPT)
        self.assertIn("cloud/container tools in unrelated applications", app.CV_PROMPT)
        self.assertIn("Do not mention these tools in unrelated letters", app.LETTER_PROMPT)

    def test_aws_docker_and_jenkins_are_recognized_without_claiming_github_actions(self):
        self.assertIn("Used AWS extensively at Gentrack", app.PROFILE)
        self.assertIn("Docker (regular professional use)", app.PROFILE)
        self.assertIn("Gentrack used Jenkins, not GitHub Actions", app.PROFILE)
        self.assertIn("Recognize extensive professional AWS use at Gentrack", app.CHECK_PROMPT)
        self.assertIn("Recognize Jenkins as CI/CD experience", app.CHECK_PROMPT)
        self.assertIn("AWS as extensive professional use at Gentrack", app.CV_PROMPT)
        self.assertIn("Docker as regular professional use", app.CV_PROMPT)
        self.assertIn("If GitHub Actions is explicitly required", app.LETTER_PROMPT)

    def test_fit_check_prompt_recognizes_computer_science_degree_as_related(self):
        degree = "Bachelor of Science in Computer Science, major in Information Technology"
        self.assertIn(degree, app.PROFILE)
        self.assertIn(degree, app.FACTS)
        self.assertIn(degree, app.CHECK_PROMPT)
        self.assertIn("or list them as gaps", app.CHECK_PROMPT)

    def test_ai_projects_are_recognized_as_personal_not_commercial_experience(self):
        for evidence in (
            "MCP server integration",
            "Chat Journal Assistant",
            "pgvector search",
            "Shellingford",
            "hosted on Fly.io",
        ):
            self.assertIn(evidence, app.PROFILE)
            self.assertIn(evidence, app.FACTS)
        self.assertIn("Do not claim commercial AI/LLM system", app.CHECK_PROMPT)
        self.assertIn("Amazon Q as a development aid", app.CHECK_PROMPT)
        self.assertIn("commercial AI system development, identify that specific gap", app.CHECK_PROMPT)
        self.assertIn("clearly labelled self-directed project experience", app.CV_PROMPT)
        self.assertIn("Chat Journal Assistant", app.CV_PROMPT)
        self.assertIn("do not make a blanket claim that he has no AI/LLM", app.LETTER_PROMPT)

    def test_both_application_styles_save_documents(self):
        for kind, role in (("non_it", "Service Station Attendant"), ("it", "Software Engineer")):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                check = {"company": "Example", "role": role, "application_type": kind,
                         "verdict": "Reasonable stretch", "matches": [], "gaps": []}
                prompts = []

                def fake_json(system, user, model=app.MODEL):
                    prompts.append(system)
                    if system == app.CHECK_PROMPT:
                        return check.copy()
                    if system == app.NOTE_PROMPT:
                        return {"location": "Christchurch", "company_and_role": []}
                    if system in (app.LETTER_PROMPT, app.NON_IT_LETTER_PROMPT):
                        return {"paragraphs": ["I am willing to learn."]}
                    return {"headline": role + " Applicant", "summary": "My background.",
                            "competencies": ["Teamwork"],
                            "experience": {key: ["Worked with colleagues."] for key, *_ in app.docs.JOBS},
                            "projects": [{"name": "Example project", "bullets": []}],
                            "skills": [{"label": "Communication", "items": "Documentation"}]}

                with patch.object(app, "ask_json", side_effect=fake_json), \
                     patch.object(app, "OBSIDIAN_FOLDER", root / "notes"), \
                     patch.object(app, "APPLICATIONS_FOLDER", root / "applications"):
                    client = app.app.test_client()
                    assessed = client.post("/check", json={"description": role}).get_json()
                    self.assertEqual(assessed["application_type"], kind)
                    response = client.post("/save", json={"description": role, "check": assessed})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.get_json()["errors"], [])
                    self.assertEqual(len(response.get_json()["saved"]), 3)
                    # Saving twice must preserve the first documents and note.
                    client.post("/save", json={"description": role, "check": assessed})

                self.assertEqual(len(list(root.rglob("*.docx"))), 4)
                self.assertEqual(len(list(root.rglob("*.md"))), 2)
                cv_path = next(root.rglob("CV_*.docx"))
                cv_text = "\n".join(p.text for p in Document(cv_path).paragraphs)
                self.assertIn(
                    "Bachelor of Science in Computer Science, major in Information Technology  -  "
                    "University of Cebu, Philippines",
                    cv_text,
                )
                letter_path = next(root.rglob("CoverLetter_*.docx"))
                letter_text = "\n".join(p.text for p in Document(letter_path).paragraphs)
                self.assertIn("Software Engineer  -  Gentrack Ltd", cv_text)
                if kind == "non_it":
                    self.assertIn(app.NON_IT_CV_PROMPT, prompts)
                    self.assertIn(app.NON_IT_LETTER_PROMPT, prompts)
                    self.assertIn("ADDITIONAL SKILLS", cv_text)
                    self.assertNotIn("Example project", cv_text)
                    self.assertNotIn("Gentrack builds", cv_text)
                    self.assertNotIn("github.com", cv_text + letter_text)
                else:
                    self.assertIn(app.CV_PROMPT, prompts)
                    self.assertIn(app.LETTER_PROMPT, prompts)
                    self.assertIn("TECHNICAL SKILLS", cv_text)
                    self.assertIn("Example project", cv_text)
                    self.assertIn("github.com", cv_text + letter_text)

    def test_missing_application_type_requires_new_check(self):
        with patch.object(app, "ask_json", return_value={"role": "Cleaner"}):
            response = app.app.test_client().post("/check", json={"description": "Cleaner"})
        self.assertEqual(response.status_code, 500)
        self.assertIn("check the job again", response.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
