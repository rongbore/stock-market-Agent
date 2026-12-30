"""Lossless timestamp parsing for offline evidence cutoffs."""
from datetime import datetime, timezone
import re

# fromisoformat alone silently truncates sub-microseconds and rolls +08:60
# into +09:00. Neither transformation is safe at an inclusive boundary.
_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?P<fraction>\.\d{1,6})?"
    r"(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", re.ASCII
)


def utc_stamp(raw, *, whole_seconds=False):
    match = _TIMESTAMP.fullmatch(raw) if type(raw) is str else None
    if not match or (whole_seconds and match["fraction"]):
        raise ValueError("invalid evidence timestamp or precision")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except OverflowError as exc:
        raise ValueError("evidence timestamp outside UTC range") from exc
