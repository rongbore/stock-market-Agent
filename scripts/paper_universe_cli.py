"""Check a private input universe and a proposed A-share paper plan, without simulating fills."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys

MAX_BYTES = 128 * 1024
SYMBOL = re.compile(r"(?:[0-9]{6}\.(?:SH|SZ)|[0-9]{4,5}\.HK)\Z")


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def load(path):
    if not path.is_file():
        raise ValueError("input must be a regular local file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("input exceeds size limit")
    return json.loads(raw, object_pairs_hook=unique)


def require_keys(value, keys):
    if type(value) is not dict or set(value) != keys:
        raise ValueError("unexpected input fields")


def instant(value):
    if type(value) is not str:
        raise ValueError("missing evidence timestamp")
    when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise ValueError("timestamp requires an explicit timezone")
    return when


def validate_plan(universe, plan):
    require_keys(universe, {"symbols"})
    require_keys(plan, {"cutoff", "candidates"})
    symbols = universe["symbols"]
    if (type(symbols) is not list or not 1 <= len(symbols) <= 1000
            or any(type(s) is not str or SYMBOL.fullmatch(s) is None for s in symbols)
            or len(set(symbols)) != len(symbols)):
        raise ValueError("universe symbols must be unique canonical market-qualified codes")
    cutoff = instant(plan["cutoff"])
    candidates = plan["candidates"]
    if type(candidates) is not list or len(candidates) > 3:
        raise ValueError("at most three candidates")
    allowed, seen, new_bps = set(symbols), set(), 0
    for row in candidates:
        require_keys(row, {"symbol", "intent", "new_allocation_bps", "evidence_at"})
        symbol, intent, allocation = (row[k] for k in ("symbol", "intent", "new_allocation_bps"))
        if type(symbol) is not str or symbol not in allowed or symbol in seen:
            raise ValueError("candidate outside universe or duplicate candidate")
        seen.add(symbol)
        if intent not in ("BUY", "SELL", "WATCH"):
            raise ValueError("unknown paper intent")
        if symbol.endswith(".HK") and intent != "WATCH":
            raise ValueError("Hong Kong candidates are observation-only")
        if type(allocation) is not int or not (
            1 <= allocation <= 500 if intent == "BUY" else allocation == 0
        ):
            raise ValueError("invalid proposed new allocation")
        if instant(row["evidence_at"]) > cutoff:
            raise ValueError("evidence is later than decision cutoff")
        new_bps += allocation
    if new_bps > 1500:
        raise ValueError("total proposed new allocation exceeds 15 percent")
    fingerprint = hashlib.sha256(json.dumps(sorted(allowed), separators=(",", ":")).encode()).hexdigest()
    plan_hash = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"status": "PREFLIGHT_ONLY", "universe_sha256": fingerprint, "plan_sha256": plan_hash,
            "candidate_count": len(seen), "new_allocation_bps": new_bps,
            "evidence_verified": False, "fills": [], "execution_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = validate_plan(load(args.universe), load(args.plan))
    except (ValueError, OSError, RecursionError, OverflowError):
        print("paper plan rejected: invalid input or outside permitted constraints", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
