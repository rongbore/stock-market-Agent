# Public board archive input checks (offline)

`scripts/public_board_archive.py` is an isolated staging check for already-reviewed public
summaries. It has no collector, renderer, persistent writer, credentials, or deployment hook.
Do not use it to convert missing 09:45 data into a real report or to assert historical availability
from a page viewed later.

The record carries the Beijing trading day, one phase, a short public summary, and dated evidence.
The caller must supply trusted exchange dates and independently verify the actual source, time first
available, and what is approved for publication. Allowed fields do not make free text safe:
review the summary, titles and permalink paths for private data before staging, and escape all
values if later rendering HTML. Links with query parameters are rejected; use a public permalink.

The cutoff is inclusive at 09:00:00, 09:45:00 or 17:00:00 Beijing time. Data time cannot be later
than availability time. A repeated identical date/phase is a no-op; a different record for an
existing phase raises an error. Missing phases stay missing. Neither this gate nor the static page
verifies historical intraday VWAP, same-window volume comparisons, or source coverage.

Local test: `python -m unittest discover -s tests -p test_public_board_archive.py`.
