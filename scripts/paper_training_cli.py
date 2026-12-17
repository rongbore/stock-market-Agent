"""Train bounded SMA candidates on local data; produce an offline review, never a deployment."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path
import sys

from scripts.backtest_data_contract import build_backtest_dataset
from scripts.paper_replay_cli import (SETTINGS, _encode, _load, load_optional_calendar,
                                      require_calendar_coverage)
from scripts.paper_risk_metrics import paper_risk_metrics
from scripts.sma_paper_backtest import MAX_BARS, _amount, _session_limits, run_guarded_paper_replay

FIELDS = {"schema_version", "data_kind", "snapshot", "settings", "execution_sessions", "training"}
TRAIN = {"incumbent_window", "candidate_windows", "train_end", "validation_end",
         "minimum_closed_trades", "max_drawdown_fraction", "minimum_return_edge"}
MIN_TRAIN = 20
MIN_TEST = 10


def train_review(config, *, calendar=None):
    if (type(config) is not dict or set(config) != FIELDS or config["schema_version"] != "0.1"
            or config["data_kind"] not in ("SYNTHETIC", "UNVERIFIED_LOCAL")):
        raise ValueError("unsupported local paper training config")
    settings, training, snapshot, sessions = (config[k] for k in
                                              ("settings", "training", "snapshot", "execution_sessions"))
    if type(settings) is not dict or set(settings) != SETTINGS:
        raise ValueError("all paper settings and costs must be explicit")
    if type(training) is not dict or set(training) != TRAIN:
        raise ValueError("all training gates must be explicit")
    if (type(snapshot) is not dict or type(snapshot.get("records")) is not list
            or not 1 <= len(snapshot["records"]) <= MAX_BARS):
        raise ValueError("expected 1 to 2000 bars")
    bars = build_backtest_dataset(snapshot, expected_adjustment="unadjusted",
                                  evidence_as_of=settings["evidence_as_of"])["bars"]
    coverage = require_calendar_coverage(config["data_kind"], calendar, snapshot)
    raw = snapshot["records"]
    dates = [b["date"] for b in bars]
    if type(sessions) is not dict or set(sessions) != set(dates):
        raise ValueError("session inputs must match observed dates exactly")
    _session_limits(bars, [{"open": _amount(bar["open"], "open", 0.000001, 10 ** 9)}
                           for bar in bars], sessions)
    if training["train_end"] not in dates or training["validation_end"] not in dates:
        raise ValueError("specify observed dates for train_end and validation_end")
    a, b = dates.index(training["train_end"]) + 1, dates.index(training["validation_end"]) + 1
    if a < MIN_TRAIN or b - a < MIN_TEST or len(dates) - b < MIN_TEST:
        raise ValueError("need at least 20 train, 10 validation, and 10 final holdout bars in order")
    incumbent, windows = training["incumbent_window"], training["candidate_windows"]
    if (type(windows) is not list or not 1 <= len(windows) <= 8
            or any(type(w) is not int or not 2 <= w <= a for w in [incumbent, *windows])
            or len(set(windows)) != len(windows) or incumbent in windows):
        raise ValueError("require 1 to 8 unique candidate windows, excluding the incumbent")
    minimum = training["minimum_closed_trades"]
    if type(minimum) is not int or not 2 <= minimum <= 100:
        raise ValueError("minimum_closed_trades must be 2 to 100")
    cap = float(_amount(training["max_drawdown_fraction"], "max_drawdown_fraction", 0.000001, 1))
    edge = float(_amount(training["minimum_return_edge"], "minimum_return_edge", 0.000001, 1))
    fingerprint = hashlib.sha256(_encode(config)).hexdigest()

    def evaluate(window, lo, hi, include_journal=False):
        begin = max(0, lo - window)
        chosen = dates[begin:hi]
        local = dict(snapshot, records=raw[begin:hi], start_date=chosen[0], end_date=chosen[-1])
        run = run_guarded_paper_replay(local, execution_sessions={d: sessions[d] for d in chosen},
                                       expected_adjustment="unadjusted", window=window,
                                       execution_start_date=dates[lo], **settings)
        score = paper_risk_metrics(run)
        summary = {"window": window, "net_return": score["observed_period_return"],
                   "max_drawdown": score["max_drawdown_fraction"],
                   "closed_trades": sum(f["side"] == "sell" for f in run["fills"]),
                   "simulated_fill_count": len(run["fills"]),
                   "costs": {"commission": run["total_commission"], "sell_tax": run["total_sell_tax"],
                             "slippage": run["total_slippage_cost"]},
                   "blocked_reasons": dict(Counter(s["reason"] for s in run["skipped"]))}
        if include_journal:
            summary["journal"] = {k: run[k] for k in ("signals", "fills", "skipped", "marks")}
        return summary

    def gates(candidate, baseline=None):
        reasons = []
        if candidate["closed_trades"] < minimum:
            reasons.append("insufficient_closed_trades")
        if candidate["max_drawdown"] > cap:
            reasons.append("drawdown_above_cap")
        if candidate["net_return"] <= 0:
            reasons.append("did_not_beat_cash")
        if baseline is not None and candidate["net_return"] - baseline["net_return"] < edge:
            reasons.append("insufficient_edge_over_incumbent")
        return reasons

    scores = []
    for window in sorted(windows):
        score = evaluate(window, 0, a)
        scores.append({**score, "rejected_reasons": gates(score)})
    eligible = [s for s in scores if not s["rejected_reasons"]]
    frozen = max(eligible, key=lambda s: (s["net_return"], -s["max_drawdown"], -s["window"]),
                 default=None)
    comparisons = {}
    disposition = "NO_ELIGIBLE_TRAINING_CANDIDATE"
    if frozen is not None:
        # Exactly one candidate reaches later periods. Never replace it with a
        # second choice after seeing validation/holdout or carry trades forward.
        for name, lo, hi in (("validation", a, b), ("holdout", b, len(dates))):
            challenger = evaluate(frozen["window"], lo, hi, include_journal=True)
            baseline = evaluate(incumbent, lo, hi)
            comparisons[name] = {
                "start": dates[lo], "end": dates[hi - 1],
                "candidate": challenger, "incumbent": baseline,
                "rejected_reasons": gates(challenger, baseline)}
        disposition = "KEEP_INCUMBENT"
        if all(not c["rejected_reasons"] for c in comparisons.values()):
            disposition = ("SYNTHETIC_DEMO_PASS" if config["data_kind"] == "SYNTHETIC"
                           else "SHADOW_REVIEW_CANDIDATE_ONLY")
    return {
        "schema_version": "0.1", "execution_mode": "OFFLINE_SIMULATION_ONLY",
        "data_kind": config["data_kind"], "config_sha256": fingerprint, "calendar_coverage": coverage,
        "train_end": dates[a - 1], "validation_end": dates[b - 1], "evidence_end": dates[-1],
        "thresholds": training, "incumbent_window_unchanged": incumbent,
        "candidate_training_scores": scores, "frozen_candidate_window": frozen["window"] if frozen else None,
        "comparisons": comparisons, "decision": disposition,
        "strategy_deployed": False, "verified_performance": False,
        "source_content_verified": False, "historical_point_in_time_verified": False,
        "limitations": ["One symbol and one fixed strategy family. Each evaluation resets cash and positions.",
                        "New trials on the same evidence can overfit; a report never promotes a strategy.",
                        "Execution bands and local evidence are unverified; not live or intraday trading."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--calendar", type=Path, help="Separately sourced local session calendar")
    args = parser.parse_args(argv)
    try:
        data = _encode(train_review(_load(args.input), calendar=load_optional_calendar(args.calendar))) + b"\n"
        with args.output.open("xb") as stream:
            stream.write(data)
    except (ValueError, OSError, RecursionError, OverflowError) as exc:
        print(f"paper training: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
