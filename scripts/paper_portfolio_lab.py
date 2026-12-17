"""Synthetic-only daily portfolio replay: rank frozen inputs and fill on the next session."""
import argparse
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

from scripts.paper_universe_cli import validate_plan

CST = timezone(timedelta(hours=8))
MAX_BYTES = 2 * 1024 * 1024
VERSION = "synthetic_rank_v1"


def schema(value, fields):
    if type(value) is not dict or set(value) != fields:
        raise ValueError("invalid schema")


def integer(value, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError("invalid integer input")
    return value


def parse_date(value):
    if type(value) is not str or date.fromisoformat(value).isoformat() != value:
        raise ValueError("noncanonical session date")
    return date.fromisoformat(value)


def encoded(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("ascii")


def checked(config):
    schema(config, {"data_kind", "initial_cash_cents", "fee_bps", "sell_tax_bps",
                    "universe", "calendar", "bars", "signals"})
    if config["data_kind"] != "SYNTHETIC":
        raise ValueError("only labeled synthetic inputs are supported")
    integer(config["initial_cash_cents"], 1, 10**12)
    for key in ("fee_bps", "sell_tax_bps"):
        integer(config[key], 0, 100)
    universe, calendar, bars, signals = (config[k] for k in ("universe", "calendar", "bars", "signals"))
    if (type(universe) is not list or not 1 <= len(universe) <= 100
            or any(type(s) is not str or not re.fullmatch(r"[0-9]{6}\.(SH|SZ)", s) for s in universe)
            or len(set(universe)) != len(universe)):
        raise ValueError("expected unique canonical SH/SZ paper universe")
    if type(calendar) is not list or not 1 <= len(calendar) <= 500:
        raise ValueError("invalid explicit synthetic session calendar")
    days = [parse_date(s) for s in calendar]
    if days != sorted(set(days)):
        raise ValueError("calendar must be unique and strictly ordered")
    if type(bars) is not dict or set(bars) != set(calendar):
        raise ValueError("bars must cover exactly the synthetic sessions")
    if type(signals) is not dict or not set(signals) <= set(calendar):
        raise ValueError("signal outside supplied calendar")
    for day in calendar:
        if type(bars[day]) is not dict or set(bars[day]) != set(universe):
            raise ValueError("bar coverage must match the full universe")
        for b in bars[day].values():
            schema(b, {"open", "close", "low_limit", "high_limit", "opening_volume", "lot", "tradable"})
            for key in ("open", "close", "low_limit", "high_limit", "lot"):
                integer(b[key], 1, 10**7)
            integer(b["opening_volume"], 0, 10**12)
            if (type(b["tradable"]) is not bool
                    or not (b["low_limit"] <= min(b["open"], b["close"])
                            <= max(b["open"], b["close"]) <= b["high_limit"])):
                raise ValueError("invalid synthetic price band")
        if day not in signals:
            continue
        if type(signals[day]) is not dict or set(signals[day]) != set(universe):
            raise ValueError("a decision requires complete same-day score coverage")
        for s in signals[day].values():
            schema(s, {"available_at", "model", "news"})
            integer(s["model"], -100, 100)
            integer(s["news"], -100, 100)
            if type(s["available_at"]) is not str:
                raise ValueError("missing signal timestamp")
            stamp = datetime.fromisoformat(s["available_at"].replace("Z", "+00:00"))
            close = datetime.combine(parse_date(day), time(15), CST)
            if stamp.tzinfo is None or not close - timedelta(days=1) < stamp <= close:
                raise ValueError("signal must be fresh and available at decision cutoff")


def choose(scores):
    combined = {s: 3 * v["model"] + v["news"] for s, v in scores.items()}
    target = sorted((s for s in combined if combined[s] > 0), key=lambda s: (-combined[s], s))[:3]
    return target, combined


def replay(config):
    checked(config)
    cash = config["initial_cash_cents"]
    fee_bps, tax_bps = config["fee_bps"], config["sell_tax_bps"]
    positions, events, equity, plans = {}, [], [], []
    peak, max_drawdown_bps = cash, 0
    pending = None

    def fees(value, side):
        # Integer cents, rounded up separately. No broker-specific minimum in this lab.
        return (value * fee_bps + 9999) // 10000 + ((value * tax_bps + 9999) // 10000 if side == "SELL" else 0)

    for day in config["calendar"]:
        bars = config["bars"][day]
        if pending is not None:
            signal_day, target = pending
            # Frozen target first; close of the execution day never enters the fill.
            legs = [(s, "SELL") for s in sorted(set(positions) - set(target))]
            legs += [(s, "BUY") for s in target if s not in positions]
            nav_at_open = cash + sum(qty * bars[s]["open"] for s, (qty, _) in positions.items())
            one_cap, daily_cap = nav_at_open * 5 // 100, nav_at_open * 15 // 100
            bought = 0
            for symbol, side in legs:
                b = bars[symbol]
                price = b["open"]
                event = {"symbol": symbol, "side": side, "signal_day": signal_day, "execution_day": day}
                reason = None
                if not b["tradable"] or not b["opening_volume"]:
                    reason = "not_tradable"
                elif (side == "BUY" and price >= b["high_limit"]
                      or side == "SELL" and price <= b["low_limit"]):
                    reason = "opening_limit"
                elif side == "SELL":
                    qty, entry = positions[symbol]
                    if entry >= day:
                        reason = "t_plus_one"
                    elif qty * price <= fees(qty * price, side):
                        reason = "fees_exceed_proceeds"
                elif len(positions) >= 3:
                    reason = "position_slots_full"
                else:
                    budget = min(cash, one_cap, max(0, daily_cap - bought))
                    lot_value = b["lot"] * price
                    # Exact integer-cents budget with rounded-up basis-point fees.
                    lots = budget * 10000 // ((10000 + fee_bps) * lot_value)
                    qty = lots * b["lot"]
                    if not qty:
                        reason = "below_one_lot_with_cost"
                if reason is None and qty > b["opening_volume"]:
                    reason = "insufficient_opening_volume"
                if reason:
                    events.append({**event, "status": "REJECTED", "reason": reason})
                    continue
                value = qty * price
                cost = fees(value, side)
                if side == "BUY":
                    if value + cost > budget:
                        raise ValueError("cash envelope violated")
                    positions[symbol] = qty, day
                    cash -= value + cost
                    bought += value + cost
                else:
                    del positions[symbol]
                    cash += value - cost
                events.append({**event, "status": "FILLED", "shares": qty, "price_cents": price,
                               "fees_cents": cost, "cash_after_cents": cash})
            pending = None  # rejection expires; a later day needs a later signal
        nav = cash + sum(qty * bars[s]["close"] for s, (qty, _) in positions.items())
        peak = max(peak, nav)
        max_drawdown_bps = max(max_drawdown_bps, (peak - nav) * 10000 // peak)
        equity.append({"day": day, "cash_cents": cash, "equity_cents": nav,
                       "positions": {s: qty for s, (qty, _) in sorted(positions.items())}})
        if day in config["signals"]:
            target, scores = choose(config["signals"][day])
            cutoff = datetime.combine(parse_date(day), time(15), CST).isoformat()
            guard = validate_plan({"symbols": config["universe"]}, {
                "cutoff": cutoff,
                "candidates": [{"symbol": symbol, "intent": "BUY" if symbol not in positions else "WATCH",
                                "new_allocation_bps": 500 if symbol not in positions else 0,
                                "evidence_at": config["signals"][day][symbol]["available_at"]}
                               for symbol in target]})
            plans.append({"day": day, "target": target, "scores": scores,
                          "preflight_plan_sha256": guard["plan_sha256"]})
            pending = day, target
    return {"data_kind": "SYNTHETIC", "version": VERSION, "mode": "OFFLINE_PAPER_ONLY",
            "config_sha256": hashlib.sha256(encoded(config)).hexdigest(),
            "real_data_verified": False, "plans": plans, "events": events, "equity": equity,
            "max_drawdown_bps": max_drawdown_bps, "last_target_unexecuted": pending is not None}


def unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate JSON key")
        out[k] = v
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if not args.input.is_file():
            raise ValueError("not a regular input file")
        with args.input.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("input too large")
        payload = encoded(replay(json.loads(raw, object_pairs_hook=unique))) + b"\n"
        with args.output.open("xb") as stream:
            stream.write(payload)
    except (OSError, ValueError, OverflowError, RecursionError):
        print("paper portfolio rejected: invalid synthetic fixture or output unavailable", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
