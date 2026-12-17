# Private paper universe preflight

The watchlist is a local JSON input. Do not commit it or a candidate plan, upload it to CI, or print symbols in errors. Synthetic examples below illustrate the schema, not an investment recommendation.

```json
{"symbols":["000001.SZ","600000.SH","0700.HK"]}
```

```json
{"cutoff":"2026-01-05T09:00:00+08:00","candidates":[{"symbol":"000001.SZ","intent":"WATCH","new_allocation_bps":0,"evidence_at":"2026-01-05T08:20:00+08:00"}]}
```

```sh
python -m scripts.paper_universe_cli --universe /private/path/universe.json --plan /private/path/plan.json
python -m unittest discover -s tests -p 'test_paper_universe_cli.py'
```

A plan can contain zero to three unique candidates, must stay inside the input list, and must have timezone-qualified evidence timestamps not later than the plan cutoff. Hong Kong listings are observation-only. `new_allocation_bps` is proposed incremental allocation (500 basis points = 5%); it is not a target position or shared ledger cap. A sell is only a proposed candidate here, not proof of available inventory. The preflight returns no fills and never opens a broker connection.

A valid timestamp is not proof of point-in-time data or real evidence. A caller must separately verify source publication time and provenance, actual positions and tradability, an independent session calendar, unadjusted prices, price limits, execution ordering, shared portfolio sizing and cost assumptions before any paper fills. Do not run the existing single-symbol replay separately on every approved stock with the same full starting cash and call that a portfolio. This CLI is a standalone preflight, not a mandatory check inside legacy single-symbol replays.
