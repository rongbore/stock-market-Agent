"""Offline metadata gate for significant global news research, never trading."""
import hashlib
import json
import re
from datetime import date
from ipaddress import IPv6Address
from urllib.parse import urlsplit

if __package__:
    from .evidence_time import utc_stamp as _stamp
else:
    from evidence_time import utc_stamp as _stamp

_KEY = re.compile(r"[a-z0-9][a-z0-9._:-]{0,127}")
_SHA = re.compile(r"[0-9a-f]{64}")
_EVENT = {"entity", "kind", "event_date", "event_key", "evidence", "impacts"}
_ROW = {"source_url", "origin_group", "source_kind", "published_at",
        "captured_at", "content_sha256", "fact_sha256"}
_IMPACT = {"subject", "relation", "direction", "horizon", "path", "condition", "invalidation"}


def _key(value):
    if type(value) is not str or not _KEY.fullmatch(value):
        raise ValueError("invalid canonical key")
    return value


def _sha(value):
    if type(value) is not str or not _SHA.fullmatch(value):
        raise ValueError("invalid digest")
    return value


def _text(value):
    if type(value) is not str or not value.strip() or len(value) > 500:
        raise ValueError("invalid impact statement")
    return value


def _url(value):
    if (type(value) is not str or not 1 <= len(value) <= 2048
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)
            or "\\" in value or "#" in value):
        raise ValueError("invalid URL")
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.port == 0 or url.netloc.endswith(":") or "%" in url.hostname):
        raise ValueError("invalid URL")
    # Normalize only the host used for grouping, preserving the original URL.
    if "[" in url.netloc:
        host = IPv6Address(url.hostname)
        if not re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", url.netloc):
            raise ValueError("invalid IP literal")
        return str(host.ipv4_mapped or host)
    host = url.hostname.encode("idna").decode("ascii").lower().removesuffix(".")
    if len(host) > 253 or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        raise ValueError("invalid source host")
    return host


def _impact(row):
    if type(row) is not dict or set(row) != _IMPACT:
        raise ValueError("invalid impact schema")
    relation = row["relation"]
    if relation not in ("DIRECT_REPORTED", "INDIRECT_HYPOTHESIS"):
        raise ValueError("invalid relationship")
    if row["direction"] not in ("positive", "negative", "mixed", "unknown"):
        raise ValueError("invalid direction")
    if row["horizon"] not in ("intraday", "days", "weeks", "months"):
        raise ValueError("invalid impact horizon")
    path = row["path"]
    if type(path) is not list or len(path) != (2 if relation == "DIRECT_REPORTED" else 3):
        raise ValueError("path must record the applicable transmission steps")
    for value in [row["subject"], row["condition"], row["invalidation"], *path]:
        _text(value)
    if path[-1] != row["subject"] or len(set(path)) != len(path):
        raise ValueError("path must terminate at subject without repeated nodes")
    return {**row, "path": list(path), "interpretation_verified": False}


def audit_event(event, cutoff, previous=None):
    """Evaluate caller-declared evidence only; review_ready is not authorization.

    The caller assigns stable event and origin-group keys and normalized fact
    hashes. This function cannot authenticate the URL, content, independence,
    timestamps, semantic equivalence, importance, or truth of the input.
    """
    if type(event) is not dict or set(event) != _EVENT:
        raise ValueError("invalid event schema")
    cutoff = _stamp(cutoff)
    day = event["event_date"]
    if type(day) is not str or date.fromisoformat(day).isoformat() != day:
        raise ValueError("invalid event date")
    identity = [_key(event[k]) for k in ("entity", "kind", "event_key")] + [day]
    event_id = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
    previous_fact_sha256 = None
    if previous is not None:
        if (type(previous) is not dict or set(previous) != {"event_id", "fact_sha256"}
                or _sha(previous["event_id"]) != event_id):
            raise ValueError("prior record must identify the same event")
        previous_fact_sha256 = _sha(previous["fact_sha256"])
    observations = event["evidence"]
    impacts = event["impacts"]
    if type(observations) is not list or len(observations) > 1000:
        raise ValueError("invalid evidence list")
    if type(impacts) is not list or len(impacts) > 30:
        raise ValueError("invalid impact list")
    impact_rows = [_impact(row) for row in impacts]

    eligible, diagnostics = [], []
    for index, row in enumerate(observations):
        try:
            if type(row) is not dict or set(row) != _ROW:
                raise ValueError("invalid evidence schema")
            host = _url(row["source_url"])
            _key(row["origin_group"])
            if row["source_kind"] not in ("official", "independent_report"):
                raise ValueError("invalid source kind")
            _sha(row["fact_sha256"])
            _sha(row["content_sha256"])
            published = _stamp(row["published_at"])
            captured = _stamp(row["captured_at"])
            if captured < published:
                raise ValueError("capture before publication")
            if captured > cutoff:
                diagnostics.append({"row": index, "reason": "late_only"})
                continue
            eligible.append((row, host, captured))
        except (ValueError, TypeError, OverflowError):
            diagnostics.append({"row": index, "reason": "invalid_evidence"})

    facts = {row["fact_sha256"] for row, _, _ in eligible}
    accepted_fact = None
    sources = 0
    status = "missing_evidence"
    if len(facts) > 1:
        status = "conflicting_facts"
    elif len(facts) == 1:
        accepted_fact = next(iter(facts))
        # Connected components conservatively combine transitive alias
        # relationships (e.g. A reposts B, B reposts C). Every row participates,
        # even a redundant row linking otherwise different declared origins.
        parent = list(range(len(eligible)))
        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        aliases = {}
        for i, (row, host, _) in enumerate(eligible):
            for alias in (("origin", row["origin_group"]), ("host", host),
                          ("digest", row["content_sha256"]), ("url", row["source_url"])):
                if alias in aliases:
                    parent[find(i)] = find(aliases[alias])
                else:
                    aliases[alias] = i
        sources = len({find(i) for i in range(len(eligible))})
        # Classification is asserted by the caller, not authenticated here.
        official = any(row["source_kind"] == "official" for row, _, _ in eligible)
        if not official and sources < 2:
            status = "insufficient_source_metadata"
        elif previous_fact_sha256 == accepted_fact:
            status = "unchanged_fact"
        elif previous_fact_sha256 is not None:
            status = "changed_fact_requires_review"
        else:
            status = "new_fact_requires_review"

    return {
        "event_id": event_id, "cutoff": cutoff.isoformat(), "status": status,
        "fact_sha256": accepted_fact, "declared_distinct_sources": sources,
        "diagnostics": diagnostics, "impacts": impact_rows,
        "metadata_review_ready": status in ("new_fact_requires_review", "changed_fact_requires_review"),
        "source_content_verified": False, "source_independence_verified": False,
        "can_notify": False, "can_execute": False,
    }
