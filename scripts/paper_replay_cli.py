"""Local-only manual paper trial or historical SMA replay; no broker connection."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from scripts.paper_risk_metrics import paper_risk_metrics
from scripts.sma_paper_backtest import MAX_BARS, run_guarded_paper_replay

MAX_BYTES = 2 * 1024 * 1024
SETTINGS = {"evidence_as_of", "initial_cash", "board_lot_size", "commission_bps",
            "minimum_fee", "sell_tax_bps", "slippage_bps"}
FIELDS = {"schema_version", "data_kind", "snapshot", "settings", "strategy", "execution_sessions"}


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _load(path):
    if not path.is_file():
        raise ValueError("input must be a regular local file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("input exceeds 2 MiB")
    return json.loads(raw, object_pairs_hook=_unique)


def build_report(config):
    if (type(config) is not dict or set(config) != FIELDS or config["schema_version"] != "0.1"
            or config["data_kind"] not in ("SYNTHETIC", "UNVERIFIED_LOCAL")):
        raise ValueError("unsupported paper replay config")
    settings, strategy, snapshot = (config[key] for key in ("settings", "strategy", "snapshot"))
    if type(settings) is not dict or set(settings) != SETTINGS:
        raise ValueError("initial cash, lot size, cutoff and all costs must be explicit")
    if (type(snapshot) is not dict or type(snapshot.get("records")) is not list
            or not 1 <= len(snapshot["records"]) <= MAX_BARS):
        raise ValueError("local snapshot must contain 1 to 2000 bars")
    if type(strategy) is not dict or not (
            (strategy.get("mode") == "manual" and set(strategy) == {"mode", "targets"}
             and type(strategy["targets"]) is dict)
            or (strategy.get("mode") == "sma" and set(strategy) == {"mode", "window"}
                and type(strategy["window"]) is int)):
        raise ValueError("strategy must be manual targets or a fixed SMA window")
    fingerprint = hashlib.sha256(_encode(config)).hexdigest()
    run = run_guarded_paper_replay(
        snapshot, execution_sessions=config["execution_sessions"], expected_adjustment="unadjusted",
        **{k: v for k, v in strategy.items() if k != "mode"}, **settings)
    return {
        "schema_version": "0.1", "execution_mode": "OFFLINE_SIMULATION_ONLY",
        "data_kind": config["data_kind"], "config_sha256": fingerprint,
        "source_content_verified": False, "historical_point_in_time_verified": False,
        "verified_performance": False, "is_trading_advice": False,
        "simulation": run, "metrics": paper_risk_metrics(run),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Local JSON replay config")
    parser.add_argument("--output", required=True, type=Path, help="New local JSON report")
    args = parser.parse_args(argv)
    try:
        payload = _encode(build_report(_load(args.input))) + b"\n"
        # No overwrite, including input or an earlier report.
        with args.output.open("xb") as stream:
            stream.write(payload)
    except (OSError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        print(f"paper replay: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
