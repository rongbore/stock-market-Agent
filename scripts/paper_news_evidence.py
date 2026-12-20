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
    """Audit timing and deduplicate deterministically; no source or fill calls."""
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
    accepted, rejected, candidates = [], [], []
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
                else:
                    candidates.append((index, {**row, "published_at": published.isoformat(),
                                               "captured_at": captured.isoformat()}))
            except (ValueError, OverflowError):
                reason = "invalid_provenance"
        if reason is not None:
            rejected.append({"row": index, "reason": reason})
    # Only eligible-at-cutoff rows take part: a later revision cannot
    # retrospectively disqualify evidence available at the decision time.
    versions = {}
    for _, row in candidates:
        key = (row["symbol"], row["source_url"])
        versions.setdefault(key, set()).add(row["content_sha256"])

    # Stable selection independent of ingestion order. Compare normalized
    # timestamps as datetimes, including fractional seconds.
    candidates.sort(key=lambda item: (
        item[1]["symbol"], item[1]["content_sha256"],
        utc_stamp(item[1]["captured_at"]), utc_stamp(item[1]["published_at"]),
        item[1]["source_url"], item[0]))
    seen = set()
    for index, row in candidates:
        key = (row["symbol"], row["content_sha256"])
        if len(versions[(row["symbol"], row["source_url"])]) > 1:
            rejected.append({"row": index, "reason": "conflicting_source_versions"})
        elif key in seen:
            rejected.append({"row": index, "reason": "duplicate_content"})
        else:
            seen.add(key)
            accepted.append(row)
    rejected.sort(key=lambda row: row["row"])
    covered = {r["symbol"] for r in accepted}
    accepted.sort(key=lambda r: (r["symbol"], utc_stamp(r["captured_at"]), r["content_sha256"]))
    return {"cutoff": cutoff.isoformat(), "eligible_metadata": accepted, "rejected": rejected,
            "missing_direct_evidence": sorted(approved - covered),
            "source_content_verified": False, "can_execute": False}
