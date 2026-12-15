# Handover to Codex: acquisition intelligence

Release candidate `0.1.0-rc1`, 15 December 2026, from specification v2. **Stop here for your audit.**
Nothing is merged, pushed, deployed, scheduled or sent. Account figures are in the private audit pack, not in Git:
`<VANTIVE_PRIVATE_DIR>/data/acquisition/AUDIT-2026-12-15.md`.

- Branch `claude/acquisition-intelligence`, local only, from `claude/local-seo-engine` at `7ced58d`. It reuses that branch's `lib/local_seo/util.py`, so merge that one first.
- Added: `scripts/acquisition.py`, `scripts/acquisition_snapshot.py`, `scripts/lib/acquisition/`, `tests/test_acquisition.py`, `tests/fixtures/acquisition/`, `docs/acquisition/`.
- Changed: one pointer each in `TOOLKIT.md` and `scripts/README.md`. No existing script changed. No new dependency.

## Repeat the checks

```
python -m unittest discover -s tests
python -m unittest tests.test_acquisition -v
python scripts/acquisition.py replay --fixture tests/fixtures/acquisition     # exit 3, "stable": true
```

Result on Windows, Python 3.14.2: 189 tests pass, 120 already on the branch and 69 new. Not run on the Linux box.
I also broke the code on purpose in 19 places on a throwaway copy. The tests caught 18. The miss, a signup cancelled before paying, now has a test.

| Section 24 and 25 | Test |
|---|---|
| Companion fixture | `CompanionFixture` (the only reader of `expected`) |
| Section 14 worked example | `test_section_14_numbers` |
| Paused campaign spend | `test_paused_ads_keep_their_spend_and_the_bridge_gap_is_shown` |
| Missing page, duplicate, partial day | `test_gaps_block_scaling`, `test_repeated_pull_uses_latest_revision_only` |
| Duplicate form, two pipeline records | `test_duplicate_form_and_two_pipeline_records` |
| Two owners, one business | `test_two_owners_one_paying_business` |
| Click tag without an ad | `test_levels_never_claim_more_than_the_evidence` |
| Booking, later poor rating | `test_booking_then_later_poor_rating` |
| Won with a zero trial invoice | `test_trial_zero_is_a_signup_without_cash` |
| Setup before service | `test_setup_is_cash_not_recurring` |
| Duplicate payment, partial refund | `test_duplicate_event_and_partial_refund` |
| Payment after the snapshot | `test_late_payment_leaves_the_earlier_view_alone` |
| Headroom, no setup slots | `test_headroom_without_room_to_deliver` |
| Frozen test, failed study lookup | `test_each_gate_holds_on_its_own` |
| Clock change, month end | `test_clock_change_and_month_end_count_each_uk_day_once` |
| Disagreeing lead counters | `test_lead_counters_that_disagree_are_held` |
| Unchanged replay | `test_unchanged_replay_writes_once_and_wakes_once` |
| No live writes | `test_an_unauthorised_write_fails_even_with_credentials`, `test_no_module_can_reach_a_client_library_or_a_live_helper`, `test_every_command_works_with_the_network_cut_and_credentials_present` |

The write test tries Meta, Stripe, GHL and WhatsApp addresses with invented keys. The block is inside this process: it proves this command cannot
write, not that the keys themselves are limited.

## Data flow

```
Groundwork Postgres --(acquisition_snapshot.py, SELECT only, NOT RUN LIVE)--> private snapshot --> acquisition.py --> private run folder
Meta figures --(hand-saved for the pilot)-------------------------------------^                        |
                                                                         ops-items --> wake.py ops (not scheduled)

Existing and untouched:
Meta insights --> Groundwork sync.ts --> meta_insights_daily --> Bridge (funnel.ts), review.ts (makes proposals, never called here)
Website form  --> site api/call-me --> Meta "Lead" event, and Groundwork call_requests
Groundwork    --> meta-sync.ts --> LeadContacted, LeadQualified, Purchase --> Meta, and meta_events
GHL           --> site api/webhooks/meta-conversion --> the same three events (whether any workflow still calls it is unverified)
meta_events "Purchase" is read by funnel.ts, sales-decision.ts (stops sales texts to signed clients) and Grokbot pilot_checks.py
```

## Why the numbers differ from the Bridge

| | Bridge today (`funnel.ts`) | This engine |
|---|---|---|
| Spend | Active ad sets, since the earliest active one began, today included | Every ad that spent, closed days only |
| Lead | One contact with a click id | Same evidence, then new, returning or unknown business |
| Genuine | Anyone not rated poor, so unrated counts | Confirmed fit only, unrated is unknown |
| Client | A `Purchase` event was recorded | A signup record. Paying needs settled service money |
| Lead counter | First non-zero of three fields | Both rules run. If they disagree, hold |

`bridge_view` reproduces the Bridge's sums from the same snapshot, so each gap can be shown side by side.

## Findings in the source, not proven incidents

1. A failed split test lookup in `sync.ts` returns an empty list, so "could not read" looks like "no tests".
2. `meta-sync.ts` uses send time as event time, and a booking counts as qualified.
3. Won sends all three events with a fixed £197, whether or not money has arrived.
4. A batch is recorded as sent in full even when Meta reports fewer received. The won search reads 100 results and does not page.
5. `meta_insights_daily` has no account column. `lead_ratings` keeps the current rating only, so past ratings cannot be rebuilt.

**Do first, before changing what `Purchase` means:** give signed clients their own recorded fact. The sales-text stop (`sales-decision.ts`) also checks
client records, submitted onboarding forms, active bookings and Won in GHL, so `Purchase` is one layer of several, but the Bridge and `pilot_checks.py` count on it too.

## Status

| Feature | Status |
|---|---|
| Identity, attribution, funnel, cash, cohorts, decision, test cards, offer sums | Tested offline |
| Spend and day-by-day form reconciliation | Verified by read-only evidence |
| Shadow events and the two qualification rules | Tested offline. Qualified events verified on real records by one read-only look. Payments and conversations not loaded |
| The five signup cases | Order of enquiry, booking, rating, signup and event verified by the same look. Payment dates **blocked** |
| Confirmed fit, cost per client | **Blocked**: no good rating or payment export exists for this group |
| `acquisition_snapshot.py` | Tested with a fake database only. Needs a read-only role in `SUPABASE_READONLY_URL`. Groundwork's own login is the `postgres` role, so do not reuse it |
| Ad recorded per enquiry ([CAPTURE.md](CAPTURE.md)), `wake.py ops` use | Awaiting activation |

Also open: browser time of first visit, placement and edit history of each ad, and whether a Meta form's lead id reaches GHL. The linked Meta and Stripe pages were not re-read, as no event or payment integration is proposed.

## Running it later

- Activation owner: Nik. Suggested gate: one full weekly cycle beside the Bridge first.
- Settings: `VANTIVE_PRIVATE_DIR`; `SUPABASE_READONLY_URL` for the snapshot script alone.
- Cost per run: no network requests, no model calls, £0. At most one wake per changed decision once connected.
- Keep snapshots and runs while cohorts are maturing, then let Nik decide. The code deletes nothing it has saved. The private `salt` file must stay with them or references stop matching.
- Roll back: stop calling the command and leave the files. No table, schedule, event or setting was changed, so nothing needs undoing.
