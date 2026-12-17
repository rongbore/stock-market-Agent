import contextlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.paper_universe_cli import main, validate_plan


class PaperUniverseTest(unittest.TestCase):
    def setUp(self):
        self.universe = {"symbols": ["000001.SZ", "600000.SH", "0700.HK"]}
        self.row = {"symbol": "000001.SZ", "intent": "BUY", "new_allocation_bps": 500,
                    "evidence_at": "2026-01-05T00:30:00Z"}
        self.plan = {"cutoff": "2026-01-05T09:00:00+08:00", "candidates": [self.row]}

    def report(self):
        return validate_plan(self.universe, self.plan)

    def test_valid_does_not_execute(self):
        result = self.report()
        self.assertEqual(result["status"], "PREFLIGHT_ONLY")
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["evidence_verified"])
        self.assertEqual(result["fills"], [])
        self.assertEqual(result["new_allocation_bps"], 500)

    def test_empty_plan_valid(self):
        self.plan["candidates"] = []
        self.assertEqual(self.report()["candidate_count"], 0)

    def test_outside_universe_rejects_sell_too(self):
        self.row.update(symbol="000002.SZ", intent="SELL", new_allocation_bps=0)
        with self.assertRaises(ValueError):
            self.report()

    def test_hk_only_watch(self):
        self.row["symbol"] = "0700.HK"
        with self.assertRaises(ValueError):
            self.report()
        self.row.update(intent="WATCH", new_allocation_bps=0)
        self.assertEqual(self.report()["candidate_count"], 1)

    def test_late_evidence_rejected(self):
        self.row["evidence_at"] = "2026-01-05T01:00:01Z"
        with self.assertRaises(ValueError):
            self.report()

    def test_cutoff_equality_accepted(self):
        self.row["evidence_at"] = "2026-01-05T01:00:00Z"
        self.assertEqual(self.report()["candidate_count"], 1)

    def test_naive_timezone_rejected(self):
        self.plan["cutoff"] = "2026-01-05T09:00:00"
        with self.assertRaises(ValueError):
            self.report()

    def test_invalid_buy_sizes(self):
        for value in (0, -1, True, 501, 500.0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.row["new_allocation_bps"] = value
                self.report()

    def test_duplicate_candidates_or_symbols_rejected(self):
        self.plan["candidates"].append(dict(self.row))
        with self.assertRaises(ValueError):
            self.report()
        self.plan["candidates"].pop()
        self.universe["symbols"].append(self.row["symbol"])
        with self.assertRaises(ValueError):
            self.report()

    def test_hash_deterministic_but_plan_sensitive(self):
        old = self.report()
        self.universe["symbols"].reverse()
        self.assertEqual(self.report(), old)
        self.row["new_allocation_bps"] -= 1
        self.assertNotEqual(self.report()["plan_sha256"], old["plan_sha256"])

    def test_cli_duplicate_json_works_fail_closed(self):
        with TemporaryDirectory() as directory:
            universe = Path(directory) / "universe.json"
            plan = Path(directory) / "plan.json"
            universe.write_text('{"symbols":["000001.SZ"],"symbols":["000001.SZ"]}')
            plan.write_text('{}')
            with contextlib.redirect_stdout(io.StringIO()) as stdout, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--universe", str(universe), "--plan", str(plan)]), 2)
                self.assertEqual(stdout.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
