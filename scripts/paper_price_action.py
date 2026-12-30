"""Offline, synthetic-only price-action diagnostics. Never constructs orders."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

VERSION = "price_action_research_v1"
MAX_BYTES = 2 * 1024 * 1024
INTERVALS = {"5m": 300, "15m": 900, "1h": 3600, "1d": 86400}
LOOKBACK = 5


def stamp(raw):
    if type(raw) is not str:
        raise ValueError("timestamp must be text")
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if value.utcoffset() is None:
        raise ValueError("timestamp requires timezone")
    return value.astimezone(timezone.utc)


def schema(value, keys):
    if type(value) is not dict or set(value) != keys:
        raise ValueError("invalid schema")


def digest(value):
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=True, sort_keys=True, allow_nan=False,
        separators=(",", ":")).encode("ascii")).hexdigest()


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid integer OHLCV")
    return value


def describe(bars):
    """Use only completed bars; compare last candle with preceding five."""
    previous = bars[-LOOKBACK-1:-1]
    last = bars[-1]
    resistance = max(b["high"] for b in previous)
    support = min(b["low"] for b in previous)
    # Consecutive non-overlapping 2-bar blocks, not forward-confirmed pivots.
    older, newer = previous[-4:-2], previous[-2:]
    high_old, high_new = max(b["high"] for b in older), max(b["high"] for b in newer)
    low_old, low_new = min(b["low"] for b in older), min(b["low"] for b in newer)
    if high_new > high_old and low_new > low_old:
        structure = "rising"
    elif high_new < high_old and low_new < low_old:
        structure = "falling"
    else:
        structure = "mixed"
    breakout = ("above_prior_range" if last["close"] > resistance else
                "below_prior_range" if last["close"] < support else "inside_prior_range")
    # A rational ratio avoids floating point drift; zero denominator is undefined.
    volume_sum = sum(b["volume_shares"] for b in previous)
    spread = last["high"] - last["low"]
    return {
        "structure": structure, "range_position": breakout,
        "prior_support_cents": support, "prior_resistance_cents": resistance,
        "last_close_cents": last["close"], "last_range_cents": spread,
        "last_body_cents": abs(last["close"] - last["open"]),
        "relative_volume": ({"numerator": last["volume_shares"] * LOOKBACK,
                             "denominator": volume_sum} if volume_sum else None),
        "last_bar_end": last["end"],
    }


def audit_frame(frame, cutoff):
    schema(frame, {"interval", "expected_ends", "bars"})
    interval = frame["interval"]
    if type(interval) is not str or interval not in INTERVALS:
        raise ValueError("invalid interval")
    ends, rows = frame["expected_ends"], frame["bars"]
    if type(ends) is not list or not LOOKBACK+1 <= len(ends) <= 250:
        raise ValueError("expected window must contain 6 to 250 bars")
    expected = [stamp(x) for x in ends]
    if expected != sorted(set(expected)) or expected[-1] > cutoff:
        raise ValueError("window must be ordered, unique, and end before or at cutoff")
    if any((b - a).total_seconds() < INTERVALS[interval] for a, b in zip(expected, expected[1:])):
        raise ValueError("overlapping expected intervals")
    if type(rows) is not list or len(rows) > 1000:
        raise ValueError("invalid bar batch")
    wanted = set(expected)
    eligible, late, outside = {}, 0, 0
    for row in rows:
        schema(row, {"end", "captured_at", "open", "high", "low", "close", "volume_shares"})
        end, captured = stamp(row["end"]), stamp(row["captured_at"])
        if captured < end:
            raise ValueError("bar captured before close")
        if captured > cutoff or end > cutoff:
            late += 1
            continue
        if end not in wanted:
            outside += 1
            continue
        for key in ("open", "high", "low", "close"):
            integer(row[key], 1, 10**9)
        integer(row["volume_shares"], 0, 10**12)
        if not row["low"] <= min(row["open"], row["close"]) <= max(row["open"], row["close"]) <= row["high"]:
            raise ValueError("inconsistent OHLC")
        clean = {**row, "end": end.isoformat(), "captured_at": captured.isoformat()}
        value = {k: v for k, v in clean.items() if k != "captured_at"}
        versions = eligible.setdefault(end, {})
        key = digest(value)
        if key not in versions or clean["captured_at"] < versions[key]["captured_at"]:
            versions[key] = clean
    missing = sorted(wanted - set(eligible))
    conflicts = sorted(end for end, values in eligible.items() if len(values) > 1)
    diagnostics = {
        "late_rows": late, "outside_window_rows": outside,
        "missing_ends": [x.isoformat() for x in missing],
        "conflicting_ends": [x.isoformat() for x in conflicts],
    }
    if missing or conflicts:
        return {"interval": interval, "status": "insufficient_or_conflicting",
                "diagnostics": diagnostics, "features": None, "snapshot_key": None}
    bars = [next(iter(eligible[end].values())) for end in expected]
    # Excludes irrelevant late arrivals and requested cutoff; binds expected
    # window, accepted first-capture evidence and feature algorithm version.
    key = digest({"version": VERSION, "interval": interval, "bars": bars})
    return {"interval": interval, "status": "metadata_complete",
            "diagnostics": diagnostics, "features": describe(bars), "snapshot_key": key}


def audit_price_action(payload):
    schema(payload, {"data_kind", "symbol", "source_id", "price_basis", "cutoff", "frames"})
    if payload["data_kind"] != "SYNTHETIC" or payload["price_basis"] != "UNADJUSTED_CENTS":
        raise ValueError("only synthetic unadjusted-cent inputs supported")
    if (type(payload["symbol"]) is not str or not re.fullmatch(r"[0-9]{6}\.(SH|SZ)", payload["symbol"])
            or type(payload["source_id"]) is not str or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", payload["source_id"])):
        raise ValueError("invalid symbol or source identifier")
    cutoff = stamp(payload["cutoff"])
    frames = payload["frames"]
    if type(frames) is not list or not 1 <= len(frames) <= len(INTERVALS):
        raise ValueError("invalid frames")
    audited = sorted((audit_frame(frame, cutoff) for frame in frames), key=lambda f: f["interval"])
    if len({f["interval"] for f in audited}) != len(audited):
        raise ValueError("duplicate interval")
    complete = all(f["status"] == "metadata_complete" for f in audited)
    features = [f["features"] for f in audited] if complete else []
    if not complete:
        hypothesis = "insufficient_evidence"
    elif len(features) < 2:
        hypothesis = "single_timeframe_only"
    elif all(f["structure"] == "rising" for f in features) and any(f["range_position"] == "above_prior_range" for f in features):
        hypothesis = "aligned_upside_structure"
    elif all(f["structure"] == "falling" for f in features) and any(f["range_position"] == "below_prior_range" for f in features):
        hypothesis = "aligned_downside_structure"
    else:
        hypothesis = "mixed_or_range_structure"
    key = digest({"version": VERSION, "symbol": payload["symbol"],
                  "source_id": payload["source_id"], "price_basis": payload["price_basis"],
                  "frames": [(f["interval"], f["snapshot_key"]) for f in audited]}) if complete else None
    return {"version": VERSION, "data_kind": "SYNTHETIC", "symbol": payload["symbol"],
            "source_id": payload["source_id"], "cutoff": cutoff.isoformat(), "frames": audited,
            "hypothesis": hypothesis, "analysis_key": key,
            "calendar_verified": False, "market_data_verified": False,
            "can_score": False, "can_execute": False}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        with args.input.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("input exceeds size limit")
        result = audit_price_action(json.loads(data, object_pairs_hook=unique_object))
    except (ValueError, OSError, OverflowError) as exc:
        parser.exit(2, f"invalid diagnostic input: {type(exc).__name__}\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
