"""Regression checks for the read-only diagnostic, using only the standard library."""
import unittest
from pathlib import Path


WORKFLOW = (Path(__file__).resolve().parents[1] / ".github" / "workflows"
            / "trusted-review-diagnostic.yml")


class TrustedReviewWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_ordinary_pr_and_review_events(self):
        # A target event can fail before a job exists, even when PR tests pass.
        self.assertNotIn("pull_request_target", self.workflow)
        self.assertIn("  pull_request:\n    types: [opened, synchronize, reopened, ready_for_review]",
                      self.workflow)
        self.assertIn("  pull_request_review:\n    types: [submitted, dismissed]", self.workflow)

    def test_read_only_token(self):
        self.assertIn("permissions:\n  contents: read\n  pull-requests: read", self.workflow)
        self.assertEqual(self.workflow.count("permissions:"), 1)
        self.assertNotIn("secrets.", self.workflow)
        self.assertNotIn(": write", self.workflow)

    def test_diagnostic_uses_default_branch_only(self):
        self.assertEqual(self.workflow.count("uses: actions/checkout@"), 1)
        self.assertIn("ref: refs/heads/${{ github.event.repository.default_branch }}",
                      self.workflow)
        self.assertIn("persist-credentials: false", self.workflow)
        self.assertNotIn("github.event.pull_request.head", self.workflow)
        self.assertIn("python -m scripts.trusted_review_diagnostic", self.workflow)
