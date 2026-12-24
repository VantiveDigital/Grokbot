# Handover to Codex: finance intelligence

Release candidate `0.1.0-rc1`, 15 December 2026, from specification v1. **Stop here for your audit.**
Nothing is merged, pushed, deployed, scheduled or sent. Account evidence is in the private audit pack, not in Git:
`<VANTIVE_PRIVATE_DIR>/data/finance/AUDIT-2026-12-15.md`.

- Branch `claude/financial-intelligence`, local only, from `claude/acquisition-intelligence` at `0c834c0`, which sits on `claude/local-seo-engine`. Merge those first.
- Added: `scripts/finance_intel.py`, `scripts/lib/finance/`, `tests/test_finance.py`, `tests/fixtures/finance/`, `docs/finance/`.
- Changed: one pointer each in `TOOLKIT.md` and `scripts/README.md`. No existing script changed. No new dependency.
- The companion fixture is committed unchanged. Its ids are synthetic, but its billing and November totals are the real aggregates from the specification. Decide whether that is acceptable before any push.

## Repeat the checks

```
python -m unittest discover -s tests
python scripts/finance_intel.py replay --fixture tests/fixtures/finance/finance-replay-v1.json     # exit 3
```

Result on Windows, Python 3.14.2: 276 tests pass, 188 already on the branch and 88 new. Not run on the Linux box.
I also broke a throwaway copy on purpose in 35 ways. The tests caught 34. The one left is a second check in `reinvest()` that the room limit already covers.

| Section 18 and 19 | Test |
|---|---|
| Companion fixture, shuffled and repeated | `CompanionFixture` (the only reader of `expected`) |
| Zero-paid trial | `test_payment_evidence_needs_money_and_the_right_dates`, `test_trials_and_arrears_are_never_expected_cash` |
| Webhook plus sync | `test_webhook_and_sync_are_one_payment` |
| Two items and an annual plan | `test_seats_discount_and_annual_plan` |
| Several contracts, one customer | `test_two_plans_for_one_business_count_once_as_a_business` |
| Pay per job plus subscription | `test_job_fees_and_subscription_are_separate_lines_for_one_client` |
| Future cancellation | `test_future_cancellation_counts_until_its_day` |
| Late full refund, 9 January refund | `test_late_full_refund_clears_the_restated_total`, `test_one_correction_has_two_dates` |
| Two part payments | `test_two_part_payments_leave_the_exact_balance` |
| Credited invoice, offline claim | `test_credit_is_not_cash`, `test_offline_mark_is_not_cash` |
| Failed fee page, unresolved currency | `test_worked_client_month`, `test_other_currency_never_mixes`, `test_missing_amount_and_foreign_money_are_named` |
| Payout and bank | `test_payout_states`, `test_payout_is_not_income` |
| Processor closing balance | `test_processor_difference_is_reported_not_forced` |
| Empty opening list, no churn | `test_empty_opening_and_no_churn` |
| Month end, leap year, clock change | `test_month_end_renewals`, `test_a_plan_billed_on_the_31st_returns_to_the_31st`, `test_clock_changes_land_in_one_month_only` |
| One ad cost, two sources | `test_ad_spend_control_is_never_added` |
| Restart after a partial page | `test_restart_neither_loses_nor_repeats` |
| Stale event | `test_a_stale_event_cannot_undo_a_later_state` |
| Cash low, payback, offer, targets | `test_the_low_point_not_the_close`, `test_worked_payback`, `test_offer_example`, `test_first_target_needs_sixteen_not_fifteen` |
| No live action | `test_no_module_can_reach_a_service_or_a_live_helper`, `test_commands_run_with_the_network_cut` |

The network block is inside this process. It proves these commands cannot write, not that the stored keys themselves are limited.

## Data flow

```
Groundwork (SELECT only) + Stripe figures from the specification --(hand-built)--> private snapshot --> finance_intel.py --> private run folder
                                                                                                        |
                                                                                 ops-items --> wake.py ops (not scheduled)
Existing and untouched:
Stripe --> Groundwork sync.ts --> finance_entries --> getPnl / getMrr --> Bridge, clients page, briefing, chat tools, Tax page
Groundwork jobs/billing.ts --> Stripe   (the only place there that writes to Stripe; never imported here)
```

There is no live exporter. `adapters.assemble()` checks saved pages, so a later exporter can prove it read everything.

## Faults found in the live Groundwork code (read from `groundwork-top3-fix`, nothing changed)

1. `getMrr` counts trials as paying.
2. `syncStripe` skips a charge once refunds bring it to zero. If it was stored earlier, the old income stays.
3. Charges are read by created date over 90 days, so a refund on an older charge is missed.
4. The charges loop stops after 10 pages without saying so. Fees read one page of 100 and do not check for a failed response, so a failure looks like no fees.
5. Subscriptions and customers read one page of 100. Only the first item is used, without quantity, discount or interval count.
6. Every Stripe charge is labelled "subscription" and has no client.
7. Dollars convert at a fixed 0.79.
8. `getRetention` divides everyone who ever left by everyone who ever paid. That is not a monthly rate.
9. Prepaid data use and the top-up that bought it can both count as costs in `getPnl`. The Tax page already leaves the use out.

Fixing these is a separate Groundwork change and needs Nik's approval. Every reader listed above would change together.

## Not done

- No fresh Stripe read. Plan states and latest invoices are the specification's own observations of 15 December.
- No bank, Stripe balance, payout, tax, drawings, reserve or owner-time evidence. Cash headroom, reinvestment and client margins are therefore withheld.
- Setup, job and service income cannot be split: invoice lines were not read.
- The offer comparison and reinvestment check are tested functions with no real inputs. The reinvestment answer is "hold".
- A refund's invoice line is unknown, so a partial refund counts against every invoice that payment touched.

## Rollback

Nothing is live. Deleting the branch and worktree removes it all, and the private folder is separate. If `ops-items` is ever scheduled, removing that one job stops it.
