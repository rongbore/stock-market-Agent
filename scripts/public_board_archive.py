"""Validate already-reviewed public summaries before staging an archive.

This is a pure, offline boundary. It does not fetch, publish, score or trade.
"""
from datetime import date, datetime, time, timedelta, timezone
import re
from urllib.parse import urlsplit

BEIJING = timezone(timedelta(hours=8))
PHASES = {"premarket": time(9), "opening_review": time(9, 45), "after_close": time(17)}
RECORD = {"day", "phase", "summary", "evidence"}
EVIDENCE = {"label", "url", "data_at", "available_at"}
STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _stamp(value):
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        raise ValueError("evidence time must include seconds and an explicit UTC offset")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(BEIJING)


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(
        ord(c) < 32 for c in value
    ):
        raise ValueError("text is missing, too long or contains control characters")
    return value.strip()


def _url(value):
    value = _text(value, 512)
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.port not in (None, 443)
            or parsed.query or parsed.fragment or "?" in value or "#" in value
            or "\\" in value or any(c.isspace() for c in value)):
        raise ValueError("use a public HTTPS permalink without credentials, query or fragment")
    return value


def validate_public_record(record, verified_trading_days):
    """Return a normalized copy; the caller supplies a trusted exchange calendar."""
    if not isinstance(record, dict) or set(record) != RECORD:
        raise ValueError("unknown or missing public record fields")
    raw_day = record["day"]
    if not isinstance(raw_day, str) or not DAY.fullmatch(raw_day):
        raise ValueError("invalid trading date")
    day = date.fromisoformat(raw_day)
    if day.weekday() >= 5 or raw_day not in verified_trading_days:
        raise ValueError("trading date not verified")
    phase = record["phase"]
    if not isinstance(phase, str) or phase not in PHASES:
        raise ValueError("unknown observation phase")
    cutoff = datetime.combine(day, PHASES[phase], BEIJING)
    summary = _text(record["summary"], 600)
    entries = record["evidence"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 8:
        raise ValueError("expected one to eight reviewed sources")
    checked = []
    for item in entries:
        if not isinstance(item, dict) or set(item) != EVIDENCE:
            raise ValueError("unknown or missing evidence fields")
        data_at, available_at = _stamp(item["data_at"]), _stamp(item["available_at"])
        if not data_at <= available_at <= cutoff:
            raise ValueError("evidence was not available by the phase cutoff")
        checked.append({
            "label": _text(item["label"], 120), "url": _url(item["url"]),
            "data_at": data_at.isoformat(), "available_at": available_at.isoformat(),
        })
    checked.sort(key=lambda row: (row["url"], row["data_at"]))
    if len({row["url"] for row in checked}) != len(checked):
        raise ValueError("duplicate evidence permalink")
    return {"day": raw_day, "phase": phase, "summary": summary, "evidence": checked}


def merge_public_records(existing, incoming, verified_trading_days):
    """Exact retries are no-ops; conflicting snapshots cannot overwrite history."""
    days = frozenset(verified_trading_days)
    indexed = {}
    for source in (existing, incoming):
        for record in source:
            normalized = validate_public_record(record, days)
            key = normalized["day"], normalized["phase"]
            if key in indexed and indexed[key] != normalized:
                raise ValueError("conflicting record for an existing date and phase")
            indexed[key] = normalized
    return sorted(indexed.values(), key=lambda r: (r["day"], PHASES[r["phase"]]))
