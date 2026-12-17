import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.paper_training_cli import train_review

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples/backtest/SYNTHETIC_paper_training.json"


class TrainingTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(FIXTURE.read_text())

    def test_two_oos_checks_never_promote_even_when_both_pass(self):
        result = train_review(self.config)
        self.assertEqual(result["frozen_candidate_window"], 2)
        self.assertEqual(result["incumbent_window_unchanged"], 7)
        self.assertEqual(result["decision"], "SYNTHETIC_DEMO_PASS")
        self.assertFalse(result["strategy_deployed"])
        self.assertFalse(result["verified_performance"])
        for block in result["comparisons"].values():
            self.assertFalse(block["rejected_reasons"])
            self.assertEqual(block["start"], block["candidate"]["journal"]["marks"][0]["date"])
            self.assertEqual(block["candidate"]["journal"]["marks"][0]["shares"], 0)

    def test_unverified_local_can_only_create_shadow_review(self):
        self.config["data_kind"] = "UNVERIFIED_LOCAL"
        snap = self.config["snapshot"]
        calendar = {"schema_version": "0.1", "exchange": snap["symbol"][-2:],
                    "start_date": snap["start_date"], "end_date": snap["end_date"],
                    "source": "synthetic validation fixture",
                    "sessions": [bar["date"] for bar in snap["records"]]}
        result = train_review(self.config, calendar=calendar)
        self.assertEqual(result["decision"], "SHADOW_REVIEW_CANDIDATE_ONLY")
        self.assertFalse(result["strategy_deployed"])

    def test_editing_only_final_holdout_cannot_refit_frozen_window(self):
        original = train_review(self.config)
        for bar in self.config["snapshot"]["records"][50:]:
            bar.update(open=10, high=10, low=10, close=10)
        new = train_review(self.config)
        self.assertEqual(new["candidate_training_scores"], original["candidate_training_scores"])
        self.assertEqual(new["frozen_candidate_window"], original["frozen_candidate_window"])
        self.assertEqual(new["comparisons"]["validation"], original["comparisons"]["validation"])
        self.assertIn("insufficient_closed_trades", new["comparisons"]["holdout"]["rejected_reasons"])
        self.assertEqual(new["decision"], "KEEP_INCUMBENT")

    def test_no_candidate_if_insufficient_training_trades(self):
        self.config["training"]["minimum_closed_trades"] = 9
        result = train_review(self.config)
        self.assertIsNone(result["frozen_candidate_window"])
        self.assertEqual(result["decision"], "NO_ELIGIBLE_TRAINING_CANDIDATE")
        self.assertEqual(result["comparisons"], {})

    def test_bad_future_session_metadata_fails_closed(self):
        date = self.config["snapshot"]["records"][-1]["date"]
        self.config["execution_sessions"][date]["upper"] = 5
        with self.assertRaisesRegex(ValueError, "invalid limit"):
            train_review(self.config)

    def test_rejects_overlapping_or_insufficient_validation(self):
        field = self.config["training"]
        field["validation_end"] = field["train_end"]
        with self.assertRaisesRegex(ValueError, "validation"):
            train_review(self.config)

    def test_rejects_duplicates_in_candidate_grid(self):
        self.config["training"]["candidate_windows"] = [2, 2]
        with self.assertRaisesRegex(ValueError, "unique"):
            train_review(self.config)

    def test_real_cli_and_no_overwrite(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "training.json"
            cmd = [sys.executable, "-m", "scripts.paper_training_cli",
                   "--input", str(FIXTURE), "--output", str(path)]
            subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True)
            first = path.read_bytes()
            self.assertEqual(json.loads(first)["decision"], "SYNTHETIC_DEMO_PASS")
            self.assertEqual(subprocess.run(cmd, cwd=ROOT, capture_output=True).returncode, 2)
            self.assertEqual(path.read_bytes(), first)
