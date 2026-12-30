import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.paper_price_action import audit_price_action

UTC = timezone.utc
CUTOFF = datetime(2027, 1, 4, 1, 45, tzinfo=UTC)


def make_frame(interval, step, direction=1):
    ends = [CUTOFF - timedelta(minutes=step*i) for i in range(6, 0, -1)]
    rows = []
    for i, end in enumerate(ends):
        price = 1000 + direction * i * 20
        rows.append({"end": end.isoformat(), "captured_at": (end + timedelta(seconds=1)).isoformat(),
                     "open": price, "high": price+5, "low": price-5,
                     "close": price+direction*4, "volume_shares": 100+i*10})
    return {"interval": interval, "expected_ends": [e.isoformat() for e in ends], "bars": rows}


def fixture():
    return {"data_kind": "SYNTHETIC", "symbol": "999999.SZ", "source_id": "synthetic",
            "price_basis": "UNADJUSTED_CENTS", "cutoff": CUTOFF.isoformat(),
            "frames": [make_frame("5m", 5), make_frame("15m", 15)]}


class TestPriceAction(unittest.TestCase):
    def test_opposite_breakouts_override_matching_prior_structure(self):
        for direction in (1, -1):
            with self.subTest(direction=direction):
                p = fixture()
                p["frames"] = [make_frame("5m", 5, direction), make_frame("15m", 15, direction)]
                last = p["frames"][1]["bars"][-1]
                price = 1000 - direction * 30
                last.update(open=price, high=price+5, low=price-5, close=price)
                result = audit_price_action(p)
                self.assertEqual(result["hypothesis"], "mixed_or_range_structure")
                self.assertIsNotNone(result["analysis_key"])
                self.assertFalse(result["can_score"])
                self.assertFalse(result["can_execute"])

    def test_one_breakout_with_other_inside_still_qualifies(self):
        for direction, expected in [(1, "aligned_upside_structure"), (-1, "aligned_downside_structure")]:
            p = fixture()
            p["frames"] = [make_frame("5m", 5, direction), make_frame("15m", 15, direction)]
            last = p["frames"][1]["bars"][-1]
            last.update(open=1050, high=1100, low=900, close=1000)
            self.assertEqual(audit_price_action(p)["hypothesis"], expected)

    def test_no_timestamp_rounding_at_cutoff(self):
        p = fixture()
        last = p["frames"][0]["bars"][-1]
        last["captured_at"] = "2027-01-04T01:45:00.0000001Z"
        with self.assertRaises(ValueError):
            audit_price_action(p)
        last["captured_at"] = "2027-01-04T09:45:00.000001+08:00"
        self.assertEqual(audit_price_action(p)["hypothesis"], "insufficient_evidence")
        last["captured_at"] = "2027-01-04T09:45:00.000000+08:00"
        self.assertEqual(audit_price_action(p)["hypothesis"], "aligned_upside_structure")

    def test_upside_and_exact_features(self):
        out = audit_price_action(fixture())
        self.assertEqual(out["hypothesis"], "aligned_upside_structure")
        for f in out["frames"]:
            self.assertEqual(f["features"]["prior_support_cents"], 995)
            self.assertEqual(f["features"]["prior_resistance_cents"], 1085)
            self.assertEqual(f["features"]["last_close_cents"], 1104)
            self.assertEqual(f["features"]["relative_volume"], {"numerator":750,"denominator":600})
        self.assertFalse(out["can_score"])
        self.assertFalse(out["can_execute"])
        self.assertFalse(out["market_data_verified"])
        self.assertFalse(out["calendar_verified"])

    def test_downside(self):
        p = fixture()
        p["frames"] = [make_frame("5m",5,-1),make_frame("15m",15,-1)]
        self.assertEqual(audit_price_action(p)["hypothesis"],"aligned_downside_structure")

    def test_mixed(self):
        p=fixture()
        p["frames"][1]=make_frame("15m",15,-1)
        self.assertEqual(audit_price_action(p)["hypothesis"],"mixed_or_range_structure")

    def test_single_timeframe(self):
        p=fixture(); p["frames"].pop()
        self.assertEqual(audit_price_action(p)["hypothesis"],"single_timeframe_only")

    def test_missing_and_conflict(self):
        p=fixture(); p["frames"][0]["bars"].pop()
        r=audit_price_action(p)
        self.assertEqual(r["hypothesis"],"insufficient_evidence")
        self.assertIsNone(r["analysis_key"])
        p=fixture(); duplicate=copy.deepcopy(p["frames"][0]["bars"][-1]); duplicate["volume_shares"]+=1
        p["frames"][0]["bars"].append(duplicate)
        r=audit_price_action(p)
        self.assertEqual(r["hypothesis"],"insufficient_evidence")
        self.assertIsNone(r["analysis_key"])

    def test_late_revision_does_not_rewrite(self):
        p=fixture(); baseline=audit_price_action(p)
        revision=copy.deepcopy(p["frames"][0]["bars"][-1])
        revision["volume_shares"]+=100
        revision["captured_at"]=(CUTOFF+timedelta(seconds=1)).isoformat()
        p["frames"][0]["bars"].append(revision)
        r=audit_price_action(p)
        self.assertEqual(r["analysis_key"],baseline["analysis_key"])
        self.assertEqual(r["hypothesis"],baseline["hypothesis"])

    def test_end_at_cutoff_capture_one_second_later(self):
        p=fixture(); frame=p["frames"][0]
        frame["expected_ends"][-1]=CUTOFF.isoformat()
        frame["bars"][-1]["end"]=CUTOFF.isoformat()
        frame["bars"][-1]["captured_at"]=(CUTOFF+timedelta(seconds=1)).isoformat()
        self.assertEqual(audit_price_action(p)["hypothesis"],"insufficient_evidence")
        frame["bars"][-1]["captured_at"]=CUTOFF.isoformat()
        self.assertEqual(audit_price_action(p)["hypothesis"],"aligned_upside_structure")

    def test_no_new_candle_key_stable_and_order_invariant(self):
        p=fixture(); old=audit_price_action(p)
        p["frames"].reverse()
        for frame in p["frames"]:
            frame["bars"].reverse()
            frame["bars"].append(copy.deepcopy(frame["bars"][0]))
        p["cutoff"]=(CUTOFF+timedelta(seconds=5)).isoformat()
        self.assertEqual(audit_price_action(p)["analysis_key"],old["analysis_key"])

    def test_new_evidence_changes_key(self):
        p=fixture(); old=audit_price_action(p)
        p["frames"][0]["bars"][-1]["volume_shares"]+=1
        self.assertNotEqual(audit_price_action(p)["analysis_key"],old["analysis_key"])

    def test_zero_volume_reference(self):
        p=fixture()
        for bar in p["frames"][0]["bars"][:-1]:
            bar["volume_shares"]=0
        r=audit_price_action(p)
        frame=next(f for f in r["frames"] if f["interval"]=="5m")
        self.assertIsNone(frame["features"]["relative_volume"])

    def test_invalid_inputs(self):
        for key, value in [("data_kind","REAL"),("price_basis","ADJUSTED"),("cutoff","2027-01-04T09:45:00")]:
            p=fixture(); p[key]=value
            with self.assertRaises(ValueError): audit_price_action(p)
        for key,value in [("high",1),("volume_shares",True),("low",-1)]:
            p=fixture(); p["frames"][0]["bars"][0][key]=value
            with self.assertRaises(ValueError): audit_price_action(p)
        p=fixture();p["frames"][0]["bars"][0]["captured_at"]="2027-01-01T00:00:00+00:00"
        with self.assertRaises(ValueError): audit_price_action(p)

    def test_duplicate_interval_and_future_window(self):
        p=fixture();p["frames"].append(copy.deepcopy(p["frames"][0]))
        with self.assertRaises(ValueError): audit_price_action(p)
        p=fixture();p["frames"][0]["expected_ends"][-1]=(CUTOFF+timedelta(seconds=1)).isoformat()
        with self.assertRaises(ValueError): audit_price_action(p)

    def test_overlapping_expected_intervals(self):
        p=fixture(); ends=p["frames"][0]["expected_ends"]
        ends[-1]=(datetime.fromisoformat(ends[-2])+timedelta(minutes=1)).isoformat()
        with self.assertRaises(ValueError): audit_price_action(p)

    def test_cli_private_input(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"synthetic.json"
            f.write_text(json.dumps(fixture()),encoding="utf-8")
            run=subprocess.run([sys.executable,"-m","scripts.paper_price_action",str(f)],capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertFalse(json.loads(run.stdout)["can_execute"])
            f.write_text("{}",encoding="utf-8")
            run=subprocess.run([sys.executable,"-m","scripts.paper_price_action",str(f)],capture_output=True,text=True)
            self.assertEqual(run.returncode,2)
            f.write_text('{"symbol":"a","symbol":"b"}',encoding="utf-8")
            run=subprocess.run([sys.executable,"-m","scripts.paper_price_action",str(f)],capture_output=True,text=True)
            self.assertEqual(run.returncode,2)


if __name__ == "__main__":
    unittest.main()
