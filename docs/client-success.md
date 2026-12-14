# Client success checks

Tells Nik which client needs attention, what changed and what to do next. It reads, compares and drafts. It never sends, edits an account or starts a paid scan.

## Flow

```
collect_evidence.py  ->  data/evidence/<slug>/     read-only GETs and SELECTs, one file per client
client_success.py    ->  data/client_record/<slug>/    one private record per client
                         data/client_success/<slug>/   call brief, monthly draft, fortnightly draft
                         data/client_success/_all/     exceptions list
client_success.py care-items | wake.py care        wakes Client Success only for changed issues
```

No model is called anywhere in this flow.

## Commands

```
python scripts/collect_evidence.py --client SLUG      # or --all (active and setting up; name prospects explicitly)
python scripts/client_success.py build --client SLUG
python scripts/client_success.py portfolio
python scripts/client_success.py care-items | python scripts/wake.py care
python scripts/wake.py pending                        # handed over, not yet acknowledged
python scripts/wake.py ack --ref <client id>:<type>
python -m unittest discover -s tests
```

Exit codes: 0 nothing to do, 3 review, 1 incomplete. A collector failure on one source is saved as an error in that source and shows as a data gap, never as zero.

## Setup

| Variable | Used for |
|---|---|
| `VANTIVE_PRIVATE_DIR` | Folder outside the checkout for `data/`, `state/`, `clients.json`. Unset keeps the old paths |
| `SUPABASE_READONLY_URL` | Groundwork, read-only role, transaction set read only |
| `STRIPE_RESTRICTED_KEY` | Subscription status and period end |
| `GHL_TOKEN_<locationId>` | That client's conversations and contacts |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GBP_REFRESH_TOKEN` | Profile performance and reviews |

Dependencies are already in `requirements.txt` (`requests`, `psycopg`). Nothing new.

## Private inputs

`data/labels/<slug>.json`, set by a reviewer. Keys are an event id or the hashed contact ref shown in the record's ledger.

```json
{"<contact ref or event id>": {"category": "genuine|other|outside_scope|uncertain",
  "reason": "asked for a house move", "confidence": "high", "sales": false, "new_job": false}}
```

`data/promises/<slug>.json`

```json
[{"id": "placement_report", "what": "Placement report", "due": "2026-12-11", "source": "where it was promised", "status": "open|done"}]
```

Set `status` to `done` and the reminder stops.

## Schemas

Evidence (input): `identity`, `groundwork`, `stripe`, `ghl`, `google`, `site`. A complete synthetic example is `tests/fixtures/client_success/evidence.json`, with `labels.json` and the `expected.json` output.

Record (output): `schema`, `client_ref`, `slug`, `held`, `identity`, `freshness`, `observations`, `billing`, `enquiries` (ledger and totals), `call_handling`, `maps`, `reviews`, `calendar`, `delivery`, `work_done`, `promises`, `site`, `issues`, `next_action`.

Observation: `client_ref`, `source`, `source_record_ref`, `metric`, `unit`, `period_start`, `period_end`, `collected_at`, `value` (null unless complete), `completeness`, `error`.

Issue: `ref` (`<client id>:<type>`), `type`, `priority`, `summary`, `action`, `fingerprint` (facts only, no run times).

## Rules

- **Identity.** Every source block must carry the registry's ids. A mismatch holds that client only. Names are never used to join.
- **Priorities.** `urgent`, `due_soon`, `investigate`, `data_gap`, `monitor`. `monitor` never wakes anyone.
- **Counting.** Unlabelled events are `uncertain`, never genuine. The same contact within 7 days is a repeat unless a reviewer marks `new_job`. Totals always add up to the ledger.
- **Drops.** 30 days against the 30 before, only when both windows have at least 25 days of data: 30% or more from a base of 5 or more.
- **Maps.** Top-three share of valid grid points. Compared only on the same grid, radius, centre, provider and term, at least 7 days apart, with 90% of points valid. A verified absence counts outside the top three.
- **Freshness.** Groundwork, GHL and Stripe 36 hours. Google and website 168 hours. A capped GHL read makes enquiries unknown.
- **Calendar.** The send date of record is Groundwork's (last Tuesday to Thursday, 3 to 7 days before renewal). The older "5 days before" date from `report_due.py` is shown as `planning_date`. Nik should pick one.
- **Drafts.** Fixed wording over verified figures. `BLOCKED:` lines mean do not send as it stands. No billing, churn or internal faults.

## Activation

Nothing is scheduled by this change. To switch on, after QA:

1. On the Grokbot machine, set the variables above and check `python scripts/check_db_access.py`.
2. Run `collect_evidence.py --all` then `client_success.py portfolio` by hand and compare with the accounts.
3. Add `collect_evidence.py --all` and `client_success.py care-items | wake.py care` to the **existing** daily Client Success pass. No new timer, no second briefing. Doodle stays the only voice to Nik.
4. Groundwork remains the only report sender.

## Rollback

- Stop: remove those two commands from the daily pass.
- Restore code: check out the previous branch. `VANTIVE_PRIVATE_DIR` is untouched, so no state is lost.
- Replay: the `seen` table already holds handed-over issues, so switching back on does not alert twice. `wake.py pending` lists anything unacknowledged.
- No rollback is needed in any live service, because nothing is written to one.

## Cost and routing

| Step | Model wakes | Paid calls | Measured |
|---|---|---|---|
| Collect 9 clients | 0 | 0 | about 105 seconds |
| Build and portfolio | 0 | 0 | under 1 second |
| `wake.py care` | 1 only when an issue is new or changed | 0 | repeat run exits 0 |

The model cost of one Client Success wake has not been measured.

## Known gaps

- Form enquiries come from new contacts with a form source. A second form from an existing contact is not counted.
- One GHL conversation returns at most 100 messages. Hitting it marks enquiries unknown.
- Call transcripts are not collected. Labels are a human or agent judgement recorded in the labels file.
- WhatsApp is not readable, so promises made there stay "unconfirmed".
- Website checks read page source and its own scripts. They do not submit forms or prove the chat widget belongs to the client.
- Phone forwarding, LeadConnector notifications and workflow settings are not readable. `call_handling` shows what happened, not how it is configured.
- A report sent outside Groundwork is not seen by `delivery`.
