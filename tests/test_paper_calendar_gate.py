import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.paper_replay_cli import build_report
from scripts.paper_training_cli import train_review

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/backtest"
REPLAY = "SYNTHETIC_guarded_paper_replay.json"
TRAIN = "SYNTHETIC_paper_training.json"


def fixture(name):
    config = json.loads((EXAMPLES / name).read_text())
    snap = config["snapshot"]
    calendar = {
        "schema_version": "0.1", "exchange": snap["symbol"][-2:],
        "start_date": snap["start_date"], "end_date": snap["end_date"],
        "source": "synthetic session list for tests",
        "sessions": [bar["date"] for bar in snap["records"]]}
    return config, calendar


class PaperCalendarTests(unittest.TestCase):
    def test_required_for_unverified_local_in_both_modes(self):
        for name, action in ((REPLAY, build_report), (TRAIN, train_review)):
            with self.subTest(name=name):
                config, _ = fixture(name)
                config["data_kind"] = "UNVERIFIED_LOCAL"
                with self.assertRaisesRegex(ValueError, "requires a separately sourced"):
                    action(config)

    def test_missing_interior_session_prevents_any_fills(self):
        config, calendar = fixture(REPLAY)
        hole = config["snapshot"]["records"].pop(1)["date"]
        config["strategy"]["targets"].pop(hole)
        config["execution_sessions"].pop(hole)
        with patch("scripts.paper_replay_cli.run_guarded_paper_replay") as ledger:
            with self.assertRaisesRegex(ValueError, f"missing 1: {hole}"):
                build_report(config, calendar=calendar)
            ledger.assert_not_called()

    def test_unexpected_bar_prevents_training(self):
        config, calendar = fixture(TRAIN)
        bad = calendar["sessions"].pop(20)
        with patch("scripts.paper_training_cli.run_guarded_paper_replay") as ledger:
            with self.assertRaisesRegex(ValueError, f"unexpected 1: {bad}"):
                train_review(config, calendar=calendar)
            ledger.assert_not_called()

    def test_matching_coverage_preserves_fills_but_not_verification(self):
        config, calendar = fixture(REPLAY)
        synthetic = build_report(config)
        config["data_kind"] = "UNVERIFIED_LOCAL"
        report = build_report(config, calendar=calendar)
        self.assertEqual(synthetic["simulation"]["fills"], report["simulation"]["fills"])
        self.assertEqual("MATCH", report["calendar_coverage"]["status"])
        self.assertEqual(64, len(report["calendar_coverage"]["calendar_sha256"]))
        self.assertFalse(report["calendar_coverage"]["exchange_calendar_verified"])
        self.assertFalse(report["verified_performance"])

    def test_foreign_exchange_calendar_rejected(self):
        config, calendar = fixture(REPLAY)
        calendar["exchange"] = "SS"
        with self.assertRaisesRegex(ValueError, "exchange/window mismatch"):
            build_report(config, calendar=calendar)

    def test_both_clis_decline_extra_session_without_artifact(self):
        for name, module in ((REPLAY, "paper_replay_cli"), (TRAIN, "paper_training_cli")):
            with self.subTest(name=name), TemporaryDirectory() as tmp:
                path = Path(tmp)
                _, calendar = fixture(name)
                calendar["sessions"].pop(1)
                src = path / "calendar.json"
                src.write_text(json.dumps(calendar))
                result = subprocess.run(
                    [sys.executable, "-m", "scripts."+module, "--input", str(EXAMPLES/name),
                     "--calendar", str(src), "--output", str(path/"output.json")],
                    cwd=ROOT, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"unexpected 1:", result.stderr)
                self.assertFalse((path/"output.json").exists())

    def test_both_clis_accept_calendar_and_echo_hash(self):
        for name, module in ((REPLAY, "paper_replay_cli"), (TRAIN, "paper_training_cli")):
            with self.subTest(name=name), TemporaryDirectory() as tmp:
                path = Path(tmp)
                _, calendar = fixture(name)
                src = path / "calendar.json"
                src.write_text(json.dumps(calendar))
                out = path / "output.json"
                subprocess.run(
                    [sys.executable, "-m", "scripts."+module, "--input", str(EXAMPLES/name),
                     "--calendar", str(src), "--output", str(out)],
                    cwd=ROOT, check=True, capture_output=True)
                self.assertEqual(json.loads(out.read_text())["calendar_coverage"]["status"], "MATCH")
