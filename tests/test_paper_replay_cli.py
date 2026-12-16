import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.paper_replay_cli import build_report

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/backtest/SYNTHETIC_guarded_paper_replay.json"


class GuardedReplayTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(EXAMPLE.read_text())

    def simulation(self):
        return build_report(self.config)["simulation"]

    def test_costs_ledger_and_last_target_not_filled(self):
        report = build_report(self.config)
        run = report["simulation"]
        buy, sell = run["fills"]
        self.assertEqual((buy["signal_date"], buy["date"], buy["quantity"]),
                         ("2026-11-03", "2026-11-04", 300))
        self.assertEqual((sell["signal_date"], sell["date"], sell["quantity"]),
                         ("2026-11-04", "2026-11-05", 300))
        self.assertEqual(buy["cash_after"], 986)
        self.assertAlmostEqual(sell["cash_after"], 2478.75075)
        self.assertEqual(run["total_commission"], 10)
        self.assertEqual(run["total_sell_tax"], 0.74925)
        self.assertTrue(run["last_signal_has_no_next_bar"])
        self.assertFalse(report["verified_performance"])
        self.assertEqual(report["execution_mode"], "OFFLINE_SIMULATION_ONLY")

    def test_blocked_order_expires(self):
        self.config["strategy"]["targets"] = {"2026-11-02": 1}
        run = self.simulation()
        self.assertEqual(run["fills"], [])
        self.assertEqual([e["reason"] for e in run["skipped"]], ["opens_at_upper_limit"])
        self.assertEqual(run["final_cash"], 10000)

    def test_suspension_rejects_even_with_positive_reported_volume(self):
        self.config["execution_sessions"]["2026-11-04"] = {
            "tradable": False, "lower": None, "upper": None}
        run = self.simulation()
        self.assertEqual(run["fills"], [])
        self.assertEqual(run["skipped"][-1]["reason"], "session_not_tradable")

    def test_open_lower_limit_blocks_exit_and_keeps_shares(self):
        self.config["execution_sessions"]["2026-11-05"]["lower"] = 5
        run = self.simulation()
        self.assertEqual([f["side"] for f in run["fills"]], ["buy"])
        self.assertEqual(run["skipped"][-1]["reason"], "opens_at_lower_limit")
        self.assertEqual(run["final_shares"], 300)

    def test_slippage_outside_price_band_is_not_clamped(self):
        self.config["execution_sessions"]["2026-11-04"]["upper"] = 30.01
        self.assertEqual(self.simulation()["skipped"][-1]["reason"], "slippage_price_outside_band")

    def test_zero_volume_blocks_fill(self):
        self.config["snapshot"]["records"][2]["volume"] = 0
        self.assertEqual(self.simulation()["skipped"][-1]["reason"], "zero_reported_volume")

    def test_cash_cannot_buy_fraction_or_borrow(self):
        self.config["settings"]["initial_cash"] = 500
        run = self.simulation()
        self.assertEqual(run["skipped"][-1]["reason"], "no_affordable_lot")
        self.assertEqual(run["final_cash"], 500)

    def test_missing_band_metadata_fails_closed(self):
        del self.config["execution_sessions"]["2026-11-04"]
        with self.assertRaisesRegex(ValueError, "every observed date"):
            self.simulation()

    def test_inconsistent_band_and_bool_weights_rejected(self):
        bad = copy.deepcopy(self.config)
        bad["execution_sessions"]["2026-11-04"]["upper"] = 29
        with self.assertRaisesRegex(ValueError, "outside band"):
            build_report(bad)
        self.config["strategy"]["targets"]["2026-11-02"] = True
        with self.assertRaisesRegex(ValueError, "integer 0 or 1"):
            self.simulation()

    def test_historical_sma_and_manual_targets_use_identical_fills(self):
        self.config["strategy"] = {"mode": "sma", "window": 2}
        sma = self.simulation()
        manual_config = copy.deepcopy(self.config)
        manual_config["strategy"] = {"mode": "manual", "targets": {
            s["signal_date"]: s["target_weight"] for s in sma["signals"]
            if s["target_weight"] is not None
        }}
        manual = build_report(manual_config)["simulation"]
        self.assertTrue(sma["fills"])
        for field in ("fills", "skipped", "marks", "final_marked_equity"):
            self.assertEqual(manual[field], sma[field], field)

    def test_later_price_change_does_not_change_early_signal_or_fill(self):
        self.config["strategy"] = {"mode": "sma", "window": 2}
        before = self.simulation()
        self.config["snapshot"]["records"][-1].update(high=12, close=12)
        after = self.simulation()
        self.assertEqual(before["signals"][:-1], after["signals"][:-1])
        self.assertEqual(before["fills"], after["fills"])

    def test_cli_real_entry_point_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "result.json"
            cmd = [sys.executable, "-m", "scripts.paper_replay_cli",
                   "--input", str(EXAMPLE), "--output", str(dest)]
            subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True)
            original = dest.read_bytes()
            self.assertEqual(json.loads(original)["data_kind"], "SYNTHETIC")
            self.assertEqual(subprocess.run(cmd, cwd=ROOT, capture_output=True).returncode, 2)
            self.assertEqual(dest.read_bytes(), original)

    def test_cli_rejects_duplicate_json_keys_without_artifact(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            src, dest = p / "input.json", p / "result.json"
            src.write_text('{"schema_version":"0.1","schema_version":"0.1"}')
            result = subprocess.run([sys.executable, "-m", "scripts.paper_replay_cli",
                                     "--input", str(src), "--output", str(dest)],
                                    cwd=ROOT, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"duplicate JSON key", result.stderr)
            self.assertFalse(dest.exists())
