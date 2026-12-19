"""Prepare audit-only, point-in-time news inputs for the paper strategy."""
from datetime import date, datetime, time, timedelta, timezone
import re
from urllib.parse import urlsplit

BEIJING = timezone(timedelta(hours=8))
TICKER = re.compile(r"[0-9]{6}\.(SH|SZ)")
HASH = re.compile(r"[0-9a-f]{64}")


def utc_stamp(raw):
    if type(raw) is not str:
        raise ValueError("timestamp must be text")
    stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("timestamp requires timezone")
    return stamp.astimezone(timezone.utc)


def audit_news(symbols, session, records):
    """Reject uncertifiable timing; do not call sources or book simulated fills."""
    if (type(symbols) is not list or not 1 <= len(symbols) <= 1000
            or any(type(s) is not str or not TICKER.fullmatch(s) for s in symbols)
            or len(set(symbols)) != len(symbols)):
        raise ValueError("invalid approved symbols")
    if type(session) is not str or date.fromisoformat(session).isoformat() != session:
        raise ValueError("invalid session date")
    cutoff = datetime.combine(date.fromisoformat(session), time(9), BEIJING)
    if type(records) is not list or len(records) > 5000:
        raise ValueError("invalid evidence batch")
    approved = set(symbols)
    accepted, rejected, seen = [], [], set()
    required = {"symbol", "source_url", "content_sha256", "published_at", "captured_at", "scope"}
    for index, row in enumerate(records):
        reason = None
        if type(row) is not dict or set(row) != required:
            reason = "invalid_schema"
        elif type(row["symbol"]) is not str or row["symbol"] not in approved:
            reason = "outside_universe"
        elif row["scope"] != "DIRECT_COMPANY":
            reason = "sector_context_only"
        else:
            try:
                raw_url = row["source_url"]
                digest = row["content_sha256"]
                if (type(raw_url) is not str or not 1 <= len(raw_url) <= 2048
                        or any(c.isspace() for c in raw_url)
                        or type(digest) is not str or not HASH.fullmatch(digest)):
                    raise ValueError("bad provenance")
                url = urlsplit(raw_url)
                if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
                    raise ValueError("bad source URL")
                published = utc_stamp(row["published_at"])
                captured = utc_stamp(row["captured_at"])
                if captured < published:
                    reason = "capture_before_publication"
                elif captured > cutoff:
                    reason = "not_available_at_cutoff"
                elif published < cutoff - timedelta(days=7):
                    reason = "stale"
                elif (row["symbol"], digest) in seen:
                    reason = "duplicate_content"
                else:
                    seen.add((row["symbol"], digest))
                    accepted.append({**row, "published_at": published.isoformat(),
                                     "captured_at": captured.isoformat()})
            except (ValueError, OverflowError):
                reason = "invalid_provenance"
        if reason is not None:
            rejected.append({"row": index, "reason": reason})
    covered = {r["symbol"] for r in accepted}
    accepted.sort(key=lambda r: (r["symbol"], r["captured_at"], r["content_sha256"]))
    return {"cutoff": cutoff.isoformat(), "eligible_metadata": accepted, "rejected": rejected,
            "missing_direct_evidence": sorted(approved - covered),
            "source_content_verified": False, "can_execute": False}
