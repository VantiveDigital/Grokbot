# Finance intelligence

Offline release candidate. It reads one saved private snapshot and explains plan value, collections, costs, client evidence and the next 13 weeks.
It cannot charge, refund, remind, message, change a budget or reach the network. It is not scheduled.

```
python scripts/finance_intel.py replay --fixture tests/fixtures/finance/finance-replay-v1.json
python scripts/finance_intel.py reconcile --offline --as-of 2026-12-15
python scripts/finance_intel.py forecast --offline --weeks 13
python scripts/finance_intel.py brief --offline
python scripts/finance_intel.py schema        # every snapshot field, its type and whether it is required
```

Exit codes: 0 complete and quiet, 3 review, 1 incomplete or error. `brief` needs the client register and Stripe plans. `reconcile` also needs
every invoice, payment, fee, processor, bank and cost source. `forecast` needs a same-day bank balance, a reserve and a full list of planned bills.

## The figures

| Name | Meaning |
|---|---|
| Active | Fixed items on active plans, after discount, per month. Annual is a twelfth, weekly is 52/12 |
| Latest invoice paid | The part of Active whose latest invoice took real money |
| Service covered | The part of Active where a paid invoice covers today |
| Trial, past due, unpaid | Own lines. Never in Active |
| Unmatched | Active, with no verified link to a client. It stays in the total |
| Cash by month | Money on the day it moved. A refund lands in the month it was paid back |
| Restated income | The same money with each refund put back beside its payment |
| Cost range | Recorded costs, less likely double bookings. Nothing is removed for you |

Lifetime value is never given. Retention stays "not enough history" until two dated client lists exist under one policy.

## Rules worth knowing

- Amounts are whole pence. Days are UK days. Cut-offs are exclusive, and a plain `--as-of` date means the end of that day.
- A missing value is unknown, not zero. A source marked incomplete stays marked in every output.
- Only a Stripe customer id, subscription id, onboarding customer id or Nik's confirmation links a payer to a client. Name, phone, amount and dates are clues.
- Conflicting copies of one transaction give no net total until someone explains them.
- The same snapshot, config and code give the same run. Runs are write-once and `latest_success.json` moves only for a complete one.

## Files in a run

`summary.json`, `forecast.json`, `exceptions.csv`, `clients.csv`, `cash_13_weeks.csv`, `brief.md`, `doodle_preview.txt`, `to_acquisition.json`, `manifest.json`.
All go to `<VANTIVE_PRIVATE_DIR>/data/finance/runs/<run_id>/`, never to Git. A save stops if it finds an email address, phone number or key.

Modules, in order: `schemas`, `adapters` (pages, cut-offs), `identity`, `recurring`, `events` (ledger), `reconcile`, `costs`, `cohorts`, `forecast`, `engine`, `publish_private`.
