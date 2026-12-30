# Global news radar: offline evidence and impact-review gate

This is an independent pure function, not a replacement for
`paper_news_evidence` or `public_board_archive`. It consumes caller-supplied
metadata for a single global event, not live headlines or historical quotes.
It does not ingest news, authenticate a publisher, verify the timestamp of
first visibility, score a strategy, send alerts, write a ledger or execute a
trade. The live-data adapter and delivery loop remain distinct future gates.

## Input and output

`audit_event(event, cutoff, previous=None)` takes a timezone-aware ISO timestamp
and a JSON-compatible event with canonical lowercase ASCII `entity`, `kind`,
`event_key`, a date, `evidence` and `impacts`. Each event key must identify
a particular occurrence, not just a company or date. The generated event ID
is stable and independent of source order and evidence revisions.
Caller-supplied prior state, if present, is exactly
`{"event_id": "...", "fact_sha256": "..."}` for the matching event. It is not
modified by the gate.

Radar and paper news timestamps require YYYY-MM-DDTHH:MM:SS with an
optional 1–6 digit fractional second and Z or ±HH:MM. Extra precision and
out-of-range offset minutes are rejected before cutoff comparisons.
Invalid evidence is excluded. An invalid radar cutoff stops the audit.

Evidence rows include original HTTPS URL, authoritative origin-group label,
declared official/independent source kind, publication time, **actual** first
capture time, content digest and digest of the normalized factual assertion.
The digest does not prove that an article contains that assertion.
Corroboration requires a declared official source or two metadata-distinct
sources. The gate groups transitive same-origin/same-host/same-content/same-URL
aliases. Host grouping normalizes case, a trailing DNS root dot, standard
library IDNA names and equivalent IPv6 spellings. Malformed ports are
rejected. This does not resolve domains, group all subdomains or establish
publisher identity. The gate cannot identify the true primary source, verify origin-group
labels or assess genuine independence. Publication after or capture after
cutoff cannot qualify. Contradictory eligible fact digests block review;
late conflicting rows remain diagnostics and do not alter earlier evidence.
Same reviewed event/fact does not trigger a new review. A changed fact is a
candidate for explicit review, not proof of significant change or permission
to notify. Never reconstruct a past capture from a later page.

Conditional impact rows identify a named public subject, direction, a direct
reported relationship or indirect hypothesis, one step or two-step path,
intraday/days/weeks/months horizon, a testable condition and invalidation.
The gate verifies only presence/structure, not business relationships or
conditions' economic meaning. `interpretation_verified` is always false.
A real assessment must compare official company evidence with plausible
alternatives, distinguish reported facts from forecasts, quantify only with
verified measurements, and leave unresolved evidence explicit. No new
positions, portfolio changes, private stock universe or broker access are
introduced.

`metadata_review_ready` is **only** a structural flag:
`source_content_verified`, `source_independence_verified`, `can_notify` and
`can_execute` are always false. Missing data is not a clean scan. Separate
collection-coverage records, source validation, materiality review and
durable idempotent delivery receipts are required before integrating an alert
adapter. Existing paper execution and public dashboard gates are unchanged.
Neither 15-minute nor 30-minute service reliability is measured by this module.

## Local synthetic tests

`python -m unittest discover -s tests -p test_global_news_radar.py -v`

No paid APIs, private identifiers, live market data, network access or
workflow/permissions changes. Synthetic event examples only; no claim of
real-source, production, trading or delivery acceptance.
