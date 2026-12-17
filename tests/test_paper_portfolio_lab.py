import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest

from scripts.paper_portfolio_lab import main, replay

A, B, C, D = "000001.SZ", "600000.SH", "600001.SH", "600002.SH"
DAYS = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]


def scores(day, *ranks):
    return {s: {"available_at": day + "T15:00:00+08:00", "model": n, "news": 0}
            for s, n in zip((A, B, C, D), ranks)}


def fixture():
    bars = {d: {s: {"open": 1000, "close": 1000, "low_limit": 900, "high_limit": 1100,
                    "lot": 100, "opening_volume": 10000, "tradable": True} for s in (A, B, C, D)} for d in DAYS}
    return {"data_kind": "SYNTHETIC", "initial_cash_cents": 10_000_000, "fee_bps": 5,
            "sell_tax_bps": 5, "universe": [A, B, C, D], "calendar": list(DAYS), "bars": bars,
            "signals": {DAYS[0]: scores(DAYS[0], 10, 12, -1, -1),
                        DAYS[1]: scores(DAYS[1], -1, 10, 20, -1),
                        DAYS[2]: scores(DAYS[2], -1, -1, -1, -1)}}


class PortfolioTest(unittest.TestCase):
    def test_shared_cash_buy_sell_and_cost(self):
        r = replay(fixture())
        self.assertEqual([(e["symbol"], e["side"], e["execution_day"]) for e in r["events"]],
                         [(B,"BUY",DAYS[1]),(A,"BUY",DAYS[1]),(A,"SELL",DAYS[2]),
                          (C,"BUY",DAYS[2]),(B,"SELL",DAYS[3]),(C,"SELL",DAYS[3])])
        self.assertTrue(all(e["status"] == "FILLED" for e in r["events"]))
        self.assertEqual(r["equity"][1]["positions"], {A: 400, B: 400})
        self.assertEqual(r["equity"][-1]["positions"], {})
        self.assertEqual(r["equity"][-1]["cash_cents"], 9_998_200)
        self.assertGreater(r["max_drawdown_bps"], 0)

    def test_close_not_used_to_fill_same_open(self):
        c = fixture()
        first = replay(c)
        c["bars"][DAYS[1]][A]["close"] = 1090
        second = replay(c)
        self.assertEqual(first["events"], second["events"])
        self.assertNotEqual(first["equity"][1], second["equity"][1])

    def test_deterministic_and_next_session_only(self):
        c = fixture()
        one = replay(c)
        self.assertEqual(one, replay(copy.deepcopy(c)))
        self.assertTrue(all(e["signal_day"] < e["execution_day"] for e in one["events"]))
        self.assertEqual(one["equity"][0]["positions"], {})

    def test_late_noise_rejected(self):
        c = fixture()
        c["signals"][DAYS[0]][A]["available_at"] = DAYS[0] + "T07:00:01Z"
        with self.assertRaises(ValueError):
            replay(c)

    def test_outside_pool_or_missing_feature_rejected(self):
        c = fixture()
        c["signals"][DAYS[0]]["000002.SZ"] = c["signals"][DAYS[0]].pop(A)
        with self.assertRaises(ValueError):
            replay(c)

    def test_missing_or_duplicate_session_rejected(self):
        for change in ("missing", "duplicate"):
            c = fixture()
            if change == "missing":
                c["bars"].pop(DAYS[1])
            else:
                c["calendar"].insert(1, DAYS[0])
            with self.subTest(change=change), self.assertRaises(ValueError):
                replay(c)

    def test_blocked_buy_expires(self):
        c = fixture()
        c["bars"][DAYS[1]][A]["open"] = 1100
        events = [e for e in replay(c)["events"] if e["symbol"] == A]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["reason"], "opening_limit")

    def test_blocked_sell_keeps_shares(self):
        c = fixture()
        c["bars"][DAYS[2]][A]["open"] = 900
        r = replay(c)
        self.assertEqual(r["events"][2]["reason"], "opening_limit")
        self.assertEqual(r["equity"][2]["positions"][A], 400)

    def test_open_liquidity_no_partial_fill(self):
        c = fixture()
        c["bars"][DAYS[1]][B]["opening_volume"] = 99
        r = replay(c)
        self.assertEqual(r["events"][0]["reason"], "insufficient_opening_volume")
        self.assertNotIn(B, r["equity"][1]["positions"])

    def test_halt_blocks_fill(self):
        c = fixture()
        c["bars"][DAYS[1]][B]["tradable"] = False
        self.assertEqual(replay(c)["events"][0]["reason"], "not_tradable")

    def test_pool_limit_postpones_add_if_exit_blocked(self):
        c = fixture()
        c["signals"][DAYS[0]][C]["model"] = 2
        c["signals"][DAYS[1]][D]["model"] = 2
        c["bars"][DAYS[2]][A]["open"] = 900
        r = replay(c)
        self.assertIn("position_slots_full", [e.get("reason") for e in r["events"]])
        self.assertEqual(len(r["equity"][2]["positions"]), 3)
        self.assertTrue(all(row["cash_cents"] >= 0 for row in r["equity"]))

    def test_news_changes_tie_and_final_date_never_fills(self):
        c = fixture()
        c["signals"][DAYS[-1]] = scores(DAYS[-1], 5, 5, -1, -1)
        c["signals"][DAYS[-1]][B]["news"] = 1
        r = replay(c)
        self.assertEqual(r["plans"][-1]["target"], [B, A])
        self.assertTrue(r["last_target_unexecuted"])
        self.assertNotIn(DAYS[-1], [e["signal_day"] for e in r["events"]])

    def test_cli_rejects_real_input_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            src, dst = Path(tmp) / "input.json", Path(tmp) / "report.json"
            c = fixture()
            c["data_kind"] = "UNVERIFIED_LOCAL"
            src.write_text(json.dumps(c))
            args = ["--input", str(src), "--output", str(dst)]
            self.assertEqual(main(args), 2)
            self.assertFalse(dst.exists())
            src.write_text(json.dumps(fixture()))
            self.assertEqual(main(args), 0)
            before = dst.read_bytes()
            self.assertEqual(main(args), 2)
            self.assertEqual(before, dst.read_bytes())


if __name__ == "__main__":
    unittest.main()
