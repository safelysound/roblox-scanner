"""Keep regression CI independent of production workflows and credentials."""
import unittest
from pathlib import Path

import yaml


class OfflineCITests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).resolve().parents[1] / ".github/workflows/tests.yml"
        self.text = self.path.read_text(encoding="utf-8")
        self.workflow = yaml.safe_load(self.text)

    def test_only_pr_and_manual_triggers(self):
        # PyYAML's YAML 1.1 loader interprets the Actions `on` key as True.
        triggers = self.workflow.get("on", self.workflow.get(True))
        self.assertEqual(set(triggers), {"pull_request", "workflow_dispatch"})
        self.assertNotIn("pull_request_target", triggers)

    def test_read_only_single_bounded_job_without_secrets(self):
        self.assertEqual(self.workflow["permissions"], {"contents": "read"})
        self.assertEqual(set(self.workflow["jobs"]), {"test"})
        job = self.workflow["jobs"]["test"]
        self.assertLessEqual(job["timeout-minutes"], 5)
        self.assertNotIn("needs", job)
        self.assertNotIn("environment", job)
        self.assertNotIn("secrets.", self.text)
        self.assertTrue(self.workflow["concurrency"]["group"].startswith("offline-tests-"))
        checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@"))
        self.assertIs(checkout["with"]["persist-credentials"], False)
        commands = [s["run"] for s in job["steps"] if "run" in s]
        self.assertEqual(commands, ["python -m pip install -r requirements.txt",
                                    "python -m unittest discover -s tests -v"])


if __name__ == "__main__":
    unittest.main()
