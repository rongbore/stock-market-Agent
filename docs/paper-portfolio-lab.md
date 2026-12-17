# Synthetic multi-symbol paper portfolio lab

Run from the repository root (Python standard library only):

```sh
python -m unittest discover -s tests -p 'test_paper_portfolio_lab.py'
python -m scripts.paper_portfolio_lab \
  --input examples/backtest/SYNTHETIC_paper_portfolio_lab.json \
  --output paper-portfolio-demo.json
```

This experimental path accepts only fixtures labeled SYNTHETIC; the caller supplies the
prices, opening volume, limits, explicit session calendar and timestamped integer inputs.
The included data and results are fictitious. No market data, model, news feed, broker,
account, persistent ledger, schedule or credentials are connected. The command writes a
new report only and does not overwrite a previous one. Identical input replays
deterministically; it is not yet a live, idempotent ledger across daily runs.

For each fixture decision day, positive scores (3 times model score plus news score)
are ranked to at most three names; ties break by code. This is a transparent synthetic
policy, not a trained model and not a recommended weighting. Complete universe coverage
is required for any supplied decision day. All decision inputs must carry an explicit
timezone and be available by 15:00 Beijing time on the synthetic decision day; trading
occurs only at the next explicitly supplied session's open. No same-day bought shares
are sold, and closing prices affect only that day's mark, not its opening fills.
Sells precede buys in the same modelled opening batch; no partial fills or auction
queue modelling. Nontradable, zero or insufficient opening volume and adverse-limit
opens are rejected. A rejection expires. The same cash account and positions apply
to each candidate. Buys are whole lots, with a 5% per-opening buy envelope and 15%
daily aggregate opening buy envelope, including modelled costs. This is not a cap on
positions after market moves. The report includes target decisions, filled/rejected
legs, daily holdings and drawdown; falling prices can lose simulated capital.

Design references (no borrowed implementation): [Microsoft Qlib portfolio strategy](https://github.com/microsoft/qlib/blob/main/docs/component/strategy.rst)
for separation of scoring from Top-K selection and [QuantConnect LEAN flow](https://github.com/QuantConnect/Lean/blob/master/Documentation/readme.md)
for separation of order intent, fill logic and portfolio. No live infrastructure is used.

Before connection to the private scheduled paper task: require formally reviewed
enforcement of the private allowlist plus independently sourced exchange sessions and
raw prices/tradability. Match the scheduled 09:00 cutoff, freeze actual scores and news
evidence, reconcile at least one external-source simulated fill or rejection, and add
persistent state with deduplication and position/fees/T+1 checks. Compare baseline vs
news/model strategy on held-out data net of realistic costs. Never count this fixture
as market performance. No actual execution integration is in scope.
