"""Finance engine: the specification's section 18 and 19 acceptance matrix. Synthetic data only, no network."""
import ast
import contextlib
import copy
import io
import json
import os
import random
import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import finance_intel as cli  # noqa: E402
import wake  # noqa: E402
from lib.acquisition import guard  # noqa: E402
from lib.finance import SCHEMA_VERSION, adapters, cohorts, config, costs, engine, events, forecast, money, publish_private, reconcile, schemas  # noqa: E402
from lib.local_seo.util import EngineError  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "finance" / "finance-replay-v1.json"
PACKAGE = ROOT / "scripts" / "lib" / "finance"
CFG = config.load()
SEEN = "2027-01-10T09:00:00Z"


def item(sub, customer, minor=19700, state="active", n="1", **kw):
    return {"subscription": sub, "item": n, "customer": customer, "state": state, "unit_minor": minor, "interval": "month", "class": "fixed", "observed_at": SEEN, **kw}


def move(tx, minor, when, kind="service", **kw):
    return {"event": kw.pop("event", f"ev-{tx}-{kind}"), "transaction": tx, "kind": kind, "signed_minor": minor, "state": kw.pop("state", "settled"),
            "occurred_at": when, "observed_at": kw.pop("seen", when), **kw}


def cost(ref, minor, when="2027-01-05", supplier="S", evidence="receipt", family="shared", **kw):
    return {"ref": ref, "minor": minor, "paid_on": when, "supplier": supplier, "evidence": evidence, "family": family, "observed_at": when, **kw}


def own(*customers):
    return [{"business": f"B-{c}", "source": "stripe", "source_ref": c, "basis": "stripe_customer_id"} for c in customers]


def base(**over):
    case = {"schema": SCHEMA_VERSION, "synthetic": True, "currency": "GBP", "default_as_of": "2027-01-11", "sources": {n: {"complete": True} for n in schemas.SOURCES},
            **{t: [] for t in schemas.ROWS}}
    case.update(over)
    return schemas.validate(case)


def run(case, known="2027-01-11", occurred=None, cfg=CFG, **kw):
    return engine.run(copy.deepcopy(case), cfg, known, occurred, **kw)


def book(moves, known="2027-01-11", occurred=None, **kw):
    return events.ledger(adapters.view(base(movements=moves, **kw), known, occurred))


class CompanionFixture(unittest.TestCase):
    def test_every_expected_value(self):
        want = json.loads(FIXTURE.read_text(encoding="utf-8"))["expected"]  # the only reader of the answers
        raw = adapters.read_raw(FIXTURE)
        self.assertNotIn("expected", raw)
        got, _ = engine.replay(raw["inputs"], CFG, schemas.upgrade(raw))
        self.assertEqual(got, want)

    def test_order_and_repeats_do_not_change_anything(self):
        raw = adapters.read_raw(FIXTURE)
        first, _ = engine.replay(raw["inputs"], CFG, schemas.upgrade(raw))
        for seed in range(5):
            x = copy.deepcopy(raw)
            x["inputs"]["ledger"]["events"] += copy.deepcopy(x["inputs"]["ledger"]["events"])
            for part in (x["inputs"]["billing"], x["inputs"]["ledger"]["events"]):
                random.Random(seed).shuffle(part)
            self.assertEqual(engine.replay(x["inputs"], CFG, schemas.upgrade(x))[0], first)

    def test_bridge_gives_a_reason_for_each_step(self):
        raw = adapters.read_raw(FIXTURE)
        b = engine.replay(raw["inputs"], CFG, schemas.upgrade(raw))[1]["bridge"]
        self.assertEqual([(s["change_minor"], s["running_minor"]) for s in b["steps"]], [(113200, 113200), (-78800, 34400), (19700, 54100)])
        self.assertEqual([s["change_minor"] for s in b["trial_pool"]["steps"]], [78800, -19700, 9700])


class Recurring(unittest.TestCase):
    def test_seats_discount_and_annual_plan(self):
        r = run(base(mappings=own("c"), contract_items=[item("s", "c", 6000, quantity=2, discount_bps=2500), item("s", "c", 120000, n="2", interval="year")]))["recurring"]
        self.assertEqual((r["active_minor"], r["active_accounts"], r["active_plans"]), (19000, 1, 1))

    def test_week_and_interval_count(self):
        r = run(base(contract_items=[item("w", "c", 1200, interval="week", interval_count=2), item("q", "d", 30000, interval_count=3)]))
        self.assertEqual({p["subscription"]: p["monthly_minor"] for p in r["plans"]}, {"w": 2600, "q": 10000})

    def test_two_plans_for_one_business_count_once_as_a_business(self):
        r = run(base(mappings=own("c"), contract_items=[item("s1", "c"), item("s2", "c", 9700)]))["recurring"]
        self.assertEqual((r["active_minor"], r["active_accounts"], r["active_plans"]), (29400, 1, 2))

    def test_rounded_lines_add_to_the_rounded_total(self):
        r = run(base(contract_items=[item(f"s{i}", f"c{i}", 1000, interval="year") for i in range(7)]))
        self.assertEqual(sum(p["monthly_minor"] for p in r["plans"]), r["recurring"]["active_minor"])
        self.assertEqual(r["recurring"]["active_minor"], 583)

    def test_unknown_price_is_not_zero(self):
        r = run(base(contract_items=[item("s", "c"), {k: v for k, v in item("t", "d").items() if k != "unit_minor"}, item("u", "e", interval="day")]))["recurring"]
        self.assertIsNone(r["active_minor"])
        self.assertEqual((r["active_known_minor"], len(r["unpriced"])), (19700, 2))

    def test_states_stay_apart(self):
        states = ["active", "trialing", "past_due", "unpaid", "paused", "incomplete", "canceled", "incomplete_expired"]
        r = run(base(contract_items=[item(s, s, 100 * 10 ** (i % 4), s) for i, s in enumerate(states)]))["recurring"]
        self.assertEqual((r["active_minor"], r["trial_minor"], r["past_due_minor"], r["stopped_or_unpaid_minor"], r["provider_reference_minor"]), (100, 1000, 10000, 101100, 10100))

    def test_future_cancellation_counts_until_its_day(self):
        c = base(contract_items=[item("s", "c", cancel_at="2027-01-20", renews_on="2027-01-15")])
        r = run(c)
        self.assertEqual((r["recurring"]["active_minor"], r["recurring"]["future_loss_minor"]), (19700, 19700))
        self.assertIn("ending", {a["kind"] for a in r["actions"]})
        self.assertEqual(run(c, "2027-01-21")["recurring"]["active_minor"], 0)
        self.assertEqual([x["day"] for x in r["cash"]["lines"]], ["2027-01-22"])  # one renewal, none after it ends

    def test_discount_ends_on_its_day(self):
        c = base(contract_items=[item("s", "c", 20000, discount_bps=5000, discount_until="2027-01-11", renews_on="2027-01-25")])
        self.assertEqual(run(c)["recurring"]["active_minor"], 10000)
        self.assertEqual(run(c, "2027-01-12")["recurring"]["active_minor"], 20000)

    def test_variable_and_one_off_items_and_test_mode_stay_out(self):
        r = run(base(contract_items=[item("a", "c", 5000, **{"class": "variable"}), item("b", "c", 30000, **{"class": "one_off"}), item("t", "c", mode="test")]))
        self.assertEqual((r["recurring"]["active_minor"], len(r["plans"])), (0, 2))

    def test_other_currency_never_mixes(self):
        r = run(base(contract_items=[item("s", "c"), item("d", "e", 10000, currency="USD")]))["recurring"]
        self.assertIsNone(r["active_minor"])
        self.assertEqual(r["active_known_minor"], 19700)

    def test_payment_evidence_needs_money_and_the_right_dates(self):
        inv = {"invoice": "i", "subscription": "s", "customer": "c", "state": "paid", "latest": True, "observed_at": SEEN, "service_from": "2027-01-01", "service_to": "2027-02-01"}
        for paid, offline, want in ((19700, False, 19700), (0, False, 0), (19700, True, 0)):
            r = run(base(contract_items=[item("s", "c")], invoices=[{**inv, "paid_minor": paid, "offline": offline}]))["recurring"]
            self.assertEqual((r["latest_invoice_paid_minor"], r["service_covered_minor"]), (want, want))


class Identity(unittest.TestCase):
    def test_a_shared_phone_is_a_clue_not_a_match(self):
        m = [{"business": "B1", "source": "stripe", "source_ref": "c", "basis": "shared_phone"}]
        r = run(base(mappings=m, contract_items=[item("s", "c")]))
        self.assertEqual(r["recurring"]["unmatched_active_minor"], 19700)
        x = next(x for x in r["exceptions"] if x["issue"] == "active_plan_not_matched")
        self.assertEqual((x["candidates"], x["evidence"]), (["B1"], "shared_phone"))

    def test_two_claims_withhold_the_client_but_keep_the_money(self):
        m = own("c") + [{"business": "B9", "source": "stripe", "source_ref": "c", "basis": "owner_confirmed"}]
        r = run(base(mappings=m, contract_items=[item("s", "c")], movements=[move("t", 19700, "2027-01-05", customer="c")], cost_months=["2027-01"]))
        self.assertEqual((r["recurring"]["active_minor"], r["recurring"]["unmatched_active_minor"]), (19700, 19700))
        self.assertEqual(r["clients"]["2027-01"]["accounts"][0]["margin_claim"], "withheld")
        self.assertEqual(r["milestones"], [])

    def test_a_link_only_applies_in_its_dates(self):
        m = [{**own("c")[0], "effective_to": "2027-01-05"}]
        self.assertEqual(run(base(mappings=m, contract_items=[item("s", "c")]))["recurring"]["unmatched_active_minor"], 19700)

    def test_a_link_starts_on_its_own_day(self):
        for start, want in (("2027-01-11", 0), ("2027-01-12", 19700)):
            c = base(mappings=[{**own("c")[0], "effective_from": start}], contract_items=[item("s", "c")])
            self.assertEqual(run(c, "2027-01-12")["recurring"]["unmatched_active_minor"], want)

    def test_client_with_no_billing_record_is_listed(self):
        r = run(base(register=[{"client": "B1", "status": "active", "observed_at": SEEN}]))
        self.assertIn("active_client_without_billing", {x["issue"] for x in r["exceptions"]})


class Ledger(unittest.TestCase):
    def test_webhook_and_sync_are_one_payment(self):
        b = book([move("t", 19700, "2027-01-05", event="webhook"), move("t", 19700, "2027-01-05", event="sync", seen="2027-01-06")])
        self.assertEqual((b["gross"]["service"], b["net_minor"], b["repeat_deliveries"]), (19700, 19700, 1))

    def test_one_correction_has_two_dates(self):
        moves = [move("p", 19700, "2026-11-16"), move("r", -5000, "2027-01-09", "refund", parent="p", seen="2027-01-11T10:00:00Z")]
        before, after = book(moves, "2027-01-11"), book(moves, "2027-01-12")
        self.assertEqual((before["net_minor"], after["net_minor"]), (19700, 14700))
        self.assertEqual({m: v["net"] for m, v in after["cash_by_month"].items()}, {"2026-11": 19700, "2027-01": -5000})
        self.assertEqual(after["restated_income_by_month"], {"2026-11": 14700})

    def test_late_full_refund_clears_the_restated_total(self):
        b = book([move("p", 19700, "2026-05-01"), move("r", -19700, "2027-01-09", "refund", parent="p")])
        self.assertEqual((b["restated_income_by_month"], b["cash_by_month"]["2026-05"]["net"]), ({"2026-05": 0}, 19700))

    def test_two_partial_refunds_both_count_and_updates_do_not(self):
        b = book([move("p", 19700, "2027-01-02"), move("r1", -1000, "2027-01-03", "refund", parent="p"), move("r2", -1000, "2027-01-04", "refund", parent="p"),
                  move("r2", -1000, "2027-01-04", "refund", parent="p", event="again", state_at="2027-01-05")])
        self.assertEqual(b["net_minor"], 17700)

    def test_a_stale_event_cannot_undo_a_later_state(self):
        late = move("p", 19700, "2027-01-02", state="pending", event="old", seen="2027-01-08")
        b = book([move("p", 19700, "2027-01-02", event="new", state_at="2027-01-03"), {**late, "state_at": "2027-01-02"}])
        self.assertEqual((b["net_minor"], b["pending"]), (19700, 0))

    def test_failed_and_pending_refunds_are_not_money_out(self):
        for state in ("failed", "pending"):
            self.assertEqual(book([move("p", 19700, "2027-01-02"), move("r", -19700, "2027-01-03", "refund", parent="p", state=state)])["net_minor"], 19700)

    def test_dispute_opens_then_is_won(self):
        p, d = move("p", 19700, "2027-01-02"), move("d", -19700, "2027-01-03", "dispute", parent="p", state="open")
        b = book([p, d])
        self.assertEqual((b["net_minor"], b["contested_minor"], b["gross"]["service"]), (0, 19700, 19700))
        b = book([p, d, {**d, "state": "won", "event": "x", "state_at": "2027-01-06"}, move("dr", 19700, "2027-01-06", "dispute_reversal", parent="p")])
        self.assertEqual((b["net_minor"], b["contested_minor"], b["gross"]["service"]), (19700, 0, 19700))

    def test_conflicts_give_no_total(self):
        for moves, gap in (([move("p", 19700, "2027-01-02"), move("p", 9700, "2027-01-02", event="b")], "transaction_conflict"),
                           ([move("r", -100, "2027-01-02", "refund", parent="gone")], "refund_without_payment"),
                           ([move("p", 100, "2027-01-02"), move("r", -200, "2027-01-02", "refund", parent="p")], "refund_exceeds_payment"),
                           ([move("p", 100, "2027-01-02", currency="USD")], "other_currency"),
                           ([move("p", 100, "2027-01-02", event="e"), move("q", 100, "2027-01-02", event="e")], "event_reused")):
            b = book(moves)
            self.assertIsNone(b["net_minor"], gap)
            self.assertIn(gap, b["gaps"])

    def test_payout_is_not_income(self):
        self.assertEqual(book([move("p", 19700, "2027-01-02"), move("po", -19000, "2027-01-03", "payout")])["net_minor"], 19700)

    def test_wrong_sign_is_rejected(self):
        with self.assertRaises(EngineError):
            base(movements=[move("r", 500, "2027-01-02", "refund")])


class Collections(unittest.TestCase):
    INV = {"invoice": "i", "subscription": "s", "customer": "c", "state": "open", "total_minor": 19700, "latest": True, "observed_at": SEEN}

    def bills(self, inv, moves=(), alloc=()):
        v = adapters.view(base(invoices=[{**self.INV, **inv}], movements=list(moves), allocations=list(alloc)), "2027-01-11")
        return reconcile.invoices(v, events.ledger(v))

    def test_two_part_payments_leave_the_exact_balance(self):
        pays = [move("a", 5000, "2027-01-02"), move("b", 7000, "2027-01-03")]
        b = self.bills({}, pays, [{"payment": p, "invoice": "i", "minor": n, "observed_at": SEEN} for p, n in (("a", 5000), ("b", 7000))])
        self.assertEqual((b["rows"][0]["remaining_minor"], b["rows"][0]["paid_minor"], b["open_minor"]), (7700, 12000, 7700))

    def test_refunded_receipt_is_not_kept_cash(self):
        moves = [move("a", 19700, "2027-01-02"), move("r", -19700, "2027-01-03", "refund", parent="a")]
        b = self.bills({"state": "paid"}, moves, [{"payment": "a", "invoice": "i", "minor": 19700, "observed_at": SEEN}])
        self.assertEqual((b["rows"][0]["paid_minor"], b["rows"][0]["remaining_minor"]), (0, 0))

    def test_credit_is_not_cash(self):
        b = self.bills({"state": "paid", "credit_minor": 19700, "remaining_minor": 0, "paid_minor": 0})
        self.assertEqual((b["rows"][0]["paid_minor"], b["open_minor"]), (0, 0))

    def test_offline_mark_is_not_cash(self):
        b = self.bills({"state": "paid", "offline": True, "paid_minor": 19700, "remaining_minor": 0})
        self.assertEqual((b["rows"][0]["paid_minor"], b["problems"][0]["issue"]), (0, "marked_paid_outside_stripe"))

    def test_balance_that_disagrees_is_shown(self):
        b = self.bills({"remaining_minor": 19700}, [move("a", 5000, "2027-01-02")], [{"payment": "a", "invoice": "i", "minor": 5000, "observed_at": SEEN}])
        self.assertEqual((b["problems"][0]["issue"], b["problems"][0]["minor"]), ("invoice_balance_differs", -5000))

    def test_over_allocation_and_spare_money(self):
        b = self.bills({}, [move("a", 5000, "2027-01-02"), move("b", 900, "2027-01-02")], [{"payment": "a", "invoice": "i", "minor": 6000, "observed_at": SEEN}])
        self.assertIn("payment_over_allocated", {p["issue"] for p in b["problems"]})
        self.assertEqual(b["unallocated_minor"], {"b": 900})

    def test_processor_difference_is_reported_not_forced(self):
        rows = [{"balance_ref": r, "type": r, "net_minor": n, "occurred_at": "2027-01-03", "observed_at": "2027-01-03"} for r, n in (("charge", 19700), ("fee", -500), ("payout", -18000))]
        frame = {"from": "2027-01-01", "to": "2027-02-01", "opening_minor": 2000}
        for closing, status, gap in ((3200, "balanced", 0), (3100, "unexplained_difference", -100), (None, "no_closing_balance", None)):
            v = adapters.view(base(balance=rows + rows[:1], processor={**frame, "closing_minor": closing}), "2027-01-11")
            p = reconcile.processor(v)
            self.assertEqual((p["computed_closing_minor"], p["status"], p["difference_minor"]), (3200, status, gap))

    def test_payout_states(self):
        po = {"payout": "po", "minor": 18000, "state": "paid", "arrives": "2027-01-05", "observed_at": SEEN}
        bank = {"bank_ref": "b", "minor": 18000, "occurred_at": "2027-01-05", "observed_at": "2027-01-06"}
        r = run(base(payouts=[po], bank=[{**bank, "payout": "po"}], movements=[move("p", 18500, "2027-01-02")]))
        self.assertEqual((r["payouts"][0]["state"], r["ledger"]["net_minor"]), ("matched", 18500))
        self.assertEqual(run(base(payouts=[po], bank=[{**bank, "payout": "po", "minor": 1}]))["payouts"][0]["state"], "amount_differs")
        loose = run(base(payouts=[po], bank=[bank]))["payouts"][0]
        self.assertEqual((loose["state"], loose["possible_bank_rows"]), ("missing_from_bank", ["b"]))
        c = base(payouts=[po])
        c["sources"]["bank"] = {"complete": False}
        self.assertEqual(run(c)["payouts"][0]["state"], "bank_not_checked")
        self.assertEqual(run(base(payouts=[{**po, "state": "failed"}]))["payouts"][0]["state"], "returned_to_stripe")


class Pages(unittest.TestCase):
    A = {"data": [{"id": "1"}, {"id": "2"}], "has_more": True, "after": None}
    B = {"data": [{"id": "2"}, {"id": "3"}], "has_more": True, "after": "2"}
    C = {"data": [{"id": "4"}], "has_more": False, "after": "3"}

    def test_complete_read_drops_overlap(self):
        r = adapters.assemble([self.A, self.B, self.C])
        self.assertEqual(([x["id"] for x in r["rows"]], r["complete"]), (["1", "2", "3", "4"], True))

    def test_restart_neither_loses_nor_repeats(self):
        first = adapters.assemble([self.A, {"error": "x"}])
        self.assertEqual((first["complete"], first["reason"], len(first["rows"])), (False, "page_failed", 2))
        for pages in ([self.B, self.C], [self.A, self.B, self.C]):
            r = adapters.assemble(pages, checkpoint=first)
            self.assertEqual(([x["id"] for x in r["rows"]], r["complete"]), (["1", "2", "3", "4"], True))

    def test_every_kind_of_short_read_is_incomplete(self):
        for pages, why in (([self.A], "no_final_page"), ([], "no_final_page"), ([self.A, self.C], "page_missing"), ([self.A, {**self.A, "after": "2"}], "cursor_repeated"),
                           ([{"data": None, "has_more": False, "after": None}], "page_failed"), ([self.A, {**self.B, "data": [{"id": "2", "x": 1}]}], "row_changed_while_reading"),
                           ([{"data": [], "has_more": True, "after": None}], "cursor_repeated"), ([{"data": [{}], "has_more": False, "after": None}], "row_without_id")):
            r = adapters.assemble(pages)
            self.assertEqual((r["complete"], r["reason"]), (False, why))
        self.assertEqual(adapters.assemble([self.A, self.B, self.C], max_pages=2)["reason"], "page_limit_with_more_records")


class Costs(unittest.TestCase):
    def review(self, rows, only=None):
        return costs.review(adapters.view(base(costs=rows), "2027-01-11"), CFG, only)

    def test_same_receipt_twice_is_one_cost(self):
        r = self.review([cost("a", 2500, receipt="R1"), cost("b", 2500, receipt="R1", evidence="bank")])
        self.assertEqual((r["recorded_minor"], r["confirmed_duplicate_minor"], r["range_minor"], r["by_family"]), (5000, 2500, [2500, 2500], {"shared": 2500}))

    def test_likely_pair_is_flagged_and_kept(self):
        r = self.review([cost("a", 2500, receipt="R1"), cost("b", 2500, "2027-01-06")])
        self.assertEqual((r["recorded_minor"], r["possible_duplicate_minor"], r["range_minor"]), (5000, 2500, [2500, 5000]))

    def test_two_real_top_ups_on_one_day_are_not_a_pair(self):
        r = self.review([cost("a", 2500, receipt="R1"), cost("b", 2500, receipt="R2"), cost("c", 2500)])
        self.assertEqual((len(r["pairs_to_check"]), r["possible_duplicate_minor"]), (1, 2500))

    def test_receipt_amounts_that_disagree_make_it_incomplete(self):
        self.assertFalse(self.review([cost("a", 2500, receipt="R1"), cost("b", 2400, receipt="R1")])["complete"])

    def test_ad_spend_control_is_never_added(self):
        r = self.review([cost("a", 49952, supplier="Meta", family="acquisition"), cost("x", 49900, supplier="Meta", evidence="control", family="acquisition")])
        self.assertEqual((r["recorded_minor"], r["controls"][0]["difference_minor"]), (49952, -52))

    def test_control_is_compared_with_its_own_month_only(self):
        rows = [cost("a", 500, "2026-11-30", "Meta"), cost("b", 900, "2026-12-30", "Meta"), cost("x", 500, "2026-11-30", "Meta", "control")]
        self.assertEqual(self.review(rows)["controls"][0]["difference_minor"], 0)

    def test_missing_amount_and_foreign_money_are_named(self):
        r = self.review([{k: v for k, v in cost("a", 1).items() if k != "minor"}, cost("b", 500, currency="USD"), cost("c", 100)])
        self.assertEqual((r["recorded_minor"], r["unknown_amounts"], r["other_currency"], r["complete"]), (100, ["a"], ["b"], False))

    def test_worked_client_month(self):
        c = base(mappings=own("c"), cost_months=["2027-01"], owner={"hourly_minor": 4000}, owner_time=[{"business": "B-c", "month": "2027-01", "minutes": 45}],
                 movements=[move("p", 19700, "2027-01-02", customer="c"), move("f", -500, "2027-01-02", "fee", parent="p"), move("s", 15000, "2027-01-03", "setup", customer="c")],
                 costs=[cost("d", 2200, family="delivery", business="B-c"), cost("g", 3000)])
        a = run(c)["clients"]["2027-01"]["accounts"][0]
        self.assertEqual((a["direct_known_minor"], a["after_owner_time_minor"], a["setup_minor"], a["after_shared_minor"], a["margin_claim"]), (17000, 14000, 15000, 14000, "supported"))
        c["sources"]["fees"] = {"complete": False, "reason": "page_failed"}
        self.assertEqual(run(c)["clients"]["2027-01"]["accounts"][0]["margin_claim"], "withheld")

    def test_shared_cost_split_adds_back(self):
        c = base(cost_months=["2027-01"], movements=[move(f"p{i}", 100, "2027-01-02", customer=f"c{i}") for i in range(3)], costs=[cost("g", 1000)])
        self.assertEqual(sorted(a["shared_share_minor"] for a in run(c)["clients"]["2027-01"]["accounts"]), [333, 333, 334])

    def test_job_fees_and_subscription_are_separate_lines_for_one_client(self):
        c = base(mappings=own("c"), cost_months=["2027-01"], movements=[move("p", 19700, "2027-01-02", customer="c"), move("j", 4000, "2027-01-03", "job_fee", customer="c")])
        rows = run(c)["clients"]["2027-01"]["accounts"]
        self.assertEqual([(a["service_minor"], a["job_fees_minor"]) for a in rows], [(19700, 4000)])


class Cohorts(unittest.TestCase):
    def test_worked_bridge(self):
        m = cohorts.movement({"A": 20000, "B": 10000, "C": 10000}, {"A": 25000, "B": 8000, "D": 19700})
        self.assertEqual((m["churn"], m["new_minor"], m["expansion_minor"], m["reduction_minor"], m["lost_minor"]), ("1/3", 19700, 5000, -2000, -10000))
        self.assertEqual(m["opening_minor"] + sum(m[k] for k in ("new_minor", "returned_minor", "expansion_minor", "reduction_minor", "lost_minor")), m["closing_minor"])

    def test_empty_opening_and_no_churn(self):
        m = cohorts.movement({}, {"A": 100})
        self.assertEqual((m["churn"], m["gross_bps"], m["net_bps"]), (None, None, None))
        self.assertIsNone(cohorts.movement({"A": 100}, {"A": 100})["lifetime_value_minor"])

    def test_returning_client_is_not_new(self):
        books = [{"day": d, "policy": "contracted", "value": v, "observed_at": d} for d, v in (("2026-11-01", {"A": 100}), ("2026-12-01", {"B": 50}), ("2027-01-01", {"A": 100, "B": 50}))]
        r = run(base(books=books))["retention"]
        self.assertEqual([(p["lost_minor"], p["new_minor"], p["returned_minor"]) for p in r["periods"]], [(-100, 50, 0), (0, 0, 100)])
        books[1]["policy"] = "active_only"
        self.assertEqual(run(base(books=books))["retention"]["status"], "policy_changed_between_books")
        self.assertEqual(run(base())["retention"]["status"], "not_enough_history")

    def test_worked_payback(self):
        flows = [(25, 28000), (55, 26000), (85, 27000)]
        p = cohorts.payback(60000, flows, 90)
        self.assertEqual([m["after_spend_minor"] for m in p["horizons"]], [-32000, -6000, 21000])
        self.assertEqual((p["first_crossing_day"], p["crossing_reversed"]), (85, False))
        self.assertTrue(cohorts.payback(60000, flows + [(88, -27000)], 90)["crossing_reversed"])
        self.assertIsNone(cohorts.payback(60000, flows, 45)["horizons"][1]["collected_minor"])
        self.assertEqual(cohorts.payback(None, flows, 90)["status"], "unknown")

    def test_weak_links_give_no_client_cost(self):
        a = run(base(acquisition={"spend_minor": 60000, "signed": 4, "paid": 0}))["acquisition"]
        self.assertEqual((a["media_per_signup_minor"], a["media_per_payer_minor"], a["payback"]["status"]), (15000, None, "unknown"))


class Forecast(unittest.TestCase):
    def healthy(self, **over):
        return base(**{"bank_position": {"available_minor": 100000, "observed_at": "2027-01-10T18:00:00Z"}, "owner": {"reserve_minor": 40000, "spend_cap_left_minor": 50000, "setup_slots": 2,
                                                                                                           "acquisition_supported": True, "open_failures": 0}, **over})

    def plan(self, ref, minor, first, every="once", **kw):
        return {"ref": ref, "minor": minor, "first": first, "every": every, "certainty": "expected", **kw}

    def test_the_low_point_not_the_close(self):
        c = self.healthy(plan=[self.plan("bill", -70000, "2027-01-11"), self.plan("money", 60000, "2027-01-15")])
        e = run(c)["cash"]["cases"]["evidenced"]
        self.assertEqual((e["rows"][0]["closing"], e["lowest_minor"], e["shortfall_minor"], e["first_breach"]["day"], e["driver"]), (90000, 30000, 10000, "2027-01-11", "bill"))
        self.assertEqual(run(c)["reinvestment"]["decision"], "hold")
        self.assertIn("reserve", {a["kind"] for a in run(c)["actions"]})

    def test_same_day_money_out_goes_first(self):
        c = self.healthy(plan=[self.plan("a_in", 60000, "2027-01-11"), self.plan("z_out", -70000, "2027-01-11")])
        self.assertEqual(run(c)["cash"]["cases"]["evidenced"]["lowest_minor"], 30000)

    def test_delayed_receipt_crosses_the_week(self):
        c = self.healthy(plan=[self.plan("bill", -50000, "2027-01-12"), self.plan("money", 60000, "2027-01-16")])
        cases = run(c)["cash"]["cases"]
        self.assertEqual((cases["evidenced"]["rows"][0]["closing"], cases["stress"]["rows"][0]["closing"]), (110000, 50000))

    def test_thirteen_rows_that_chain(self):
        rows = run(self.healthy(plan=[self.plan("ads", -1500, "2027-01-11", "day")]))["cash"]["cases"]["evidenced"]["rows"]
        self.assertEqual((len(rows), rows[-1]["closing"]), (13, 100000 - 1500 * 91))
        self.assertTrue(all(a["closing"] == b["opening"] for a, b in zip(rows, rows[1:])))

    def test_trials_and_arrears_are_never_expected_cash(self):
        c = self.healthy(contract_items=[item("t", "c", state="trialing", trial_end="2027-01-20"), item("p", "d", state="past_due")],
                         invoices=[{"invoice": "i", "subscription": "p", "state": "open", "remaining_minor": 19700, "observed_at": SEEN}])
        r = run(c)["cash"]
        self.assertEqual(sum(x["in"] for x in r["cases"]["evidenced"]["rows"]), 0)
        self.assertGreater(sum(x["in"] for x in r["cases"]["trials_convert"]["rows"]), 0)
        self.assertEqual([(u["kind"], u["certainty"]) for u in r["undated"]], [("open_invoice", "conditional")])

    def test_payout_and_the_sale_behind_it_are_not_both_added(self):
        c = self.healthy(contract_items=[item("s", "c", renews_on="2027-01-08")], movements=[move("p", 19700, "2027-01-08", customer="c")],
                         payouts=[{"payout": "po", "minor": 19200, "state": "in_transit", "arrives": "2027-01-13", "observed_at": SEEN}])
        lines = [x for x in run(c)["cash"]["lines"] if x["day"] < "2027-02-01"]
        self.assertEqual([(x["kind"], x["minor"]) for x in lines], [("payout_in_transit", 19200)])

    def test_real_fee_is_used_when_known(self):
        c = self.healthy(contract_items=[item("s", "c", renews_on="2027-02-05")], movements=[move("p", 19700, "2027-01-05", customer="c"), move("f", -316, "2027-01-05", "fee", parent="p")])
        self.assertEqual((run(c)["cash"]["lines"][0]["minor"], run(c)["cash"]["fees_estimated"]), (19384, False))

    def test_unknown_inputs_never_become_headroom(self):
        r = run(self.healthy(bank_position=None, plan=[self.plan("bill", -500, "2027-01-12")]))
        e = r["cash"]["cases"]["evidenced"]
        self.assertEqual((e["lowest_minor"], e["rows"][0]["closing"], e["rows"][0]["headroom"], e["lowest_net_movement_minor"]), (None, None, None, -500))
        self.assertEqual((r["reinvestment"]["decision"], r["reinvestment"]["room_minor"]), ("hold", None))
        old = run(self.healthy(bank_position={"available_minor": 100000, "observed_at": "2027-01-08T18:00:00Z"}))["cash"]
        self.assertEqual((old["opening_minor"], old["balance_out_of_date"]), (None, True))

    def test_undated_bill_blocks_a_headroom_claim(self):
        r = run(self.healthy(plan=[{"ref": "tax", "minor": -50000, "every": "once", "certainty": "expected"}]))
        self.assertIn("undated_obligation", r["cash"]["blockers"])

    def test_reinvestment_reports_the_tightest_limit(self):
        c = self.healthy()
        r = run(c)
        self.assertEqual((r["reinvestment"]["decision"], r["reinvestment"]["tightest"], r["reinvestment"]["room_minor"]), ("review_possible", "spend_cap", 50000))
        ask = forecast.reinvest(r["cash"], c["owner"], CFG, [(date(2027, 1, 12), -70000)])
        self.assertEqual((ask["decision"], ask["shortfall_after"]["evidenced"]), ("hold", 10000))
        c["owner"]["setup_slots"] = 0
        self.assertEqual(run(c)["reinvestment"]["tightest"], "setup_slots")

    def test_change_since_last_forecast(self):
        old = run(self.healthy())["cash"]["cases"]["evidenced"]["rows"]
        new = run(self.healthy(plan=[self.plan("bill", -900, "2027-01-20")]), previous=old)["cash"]
        self.assertEqual(new["largest_adverse_change"], (-900, "2027-01-18"))

    def test_month_end_renewals(self):
        from lib.finance.recurring import next_renewals
        self.assertEqual([d.isoformat() for d in next_renewals(date(2028, 1, 31), date(2028, 5, 1))], ["2028-01-31", "2028-02-29", "2028-03-31", "2028-04-30"])

    def test_a_plan_billed_on_the_31st_returns_to_the_31st(self):
        c = self.healthy(contract_items=[item("s", "c", renews_on="2027-02-28", billing_day=31)])
        self.assertEqual([x["ref"][-5:] for x in run(c)["cash"]["lines"]], ["02-28", "03-31"])

    def test_clock_changes_land_in_one_month_only(self):
        # 23:30 UTC on 31 March is already 1 April in the UK, and 23:30 UTC on 31 October is still October.
        b = book([move("a", 100, "2027-03-31T23:30:00Z"), move("b", 100, "2027-10-31T23:30:00Z")], "2027-12-01")
        self.assertEqual({m: v["net"] for m, v in b["cash_by_month"].items()}, {"2027-04": 100, "2027-10": 100})
        self.assertEqual(money.at("2027-07-01").isoformat(), "2027-06-30T23:00:00+00:00")


class Growth(unittest.TestCase):
    def test_first_target_needs_sixteen_not_fifteen(self):
        self.assertEqual(54100 + 15 * 19700, 349600)
        self.assertEqual([t["plans"] for t in forecast.plans_needed(54100, 19700, CFG["targets_minor"])], [16, 23, 49])
        self.assertEqual(forecast.plans_needed(400000, 19700, [350000])[0]["plans"], 0)

    def grow(self, items, **s):
        return run(base(contract_items=items, scenarios={"x": s}))["growth"]["x"]

    def test_no_new_sales_leaves_trials_out(self):
        r = run(base(contract_items=[item("s", "c"), item("t", "d", state="trialing", trial_end="2027-01-20")]))["growth"]["no_new_sales"]["rows"]
        self.assertEqual((len(r), {x["total_minor"] for x in r}), (12, {19700}))

    def test_each_rate_once_with_its_delay_and_a_setup_cap(self):
        g = self.grow([], requests=10, request_to_signup="0.4", signup_to_paid="0.5", months_to_pay=1, setup_slots=2)
        self.assertEqual([r["new_clients_minor"] for r in g["rows"][:3]], [0, 19700, 39400])
        self.assertEqual([r["setups_waiting_tenths"] for r in g["rows"][:2]], [20, 40])

    def test_cancellation_and_price_step_take_effect_on_their_dates(self):
        g = self.grow([item("s", "c", cancel_at="2027-03-10"), item("p", "d", 20000, discount_bps=5000, discount_until="2027-04-05")])
        self.assertEqual([r["total_minor"] for r in g["rows"][:3]], [29700, 10000, 20000])

    def test_target_months_are_confirmed(self):
        g = run(base(contract_items=[item("s", "c", 360000)], scenarios={"x": {"monthly_loss": "0.02"}}))["growth"]["x"]
        self.assertEqual(g["targets"]["350000"], {"first_month": "2027-02", "held_next_month": False})
        self.assertIsNone(g["targets"]["500000"])

    def test_impossible_share_is_refused(self):
        with self.assertRaises(ValueError):
            self.grow([], signup_to_paid="1.5")

    def test_offer_example(self):
        o = forecast.offer({"eligible": 20, "service_paid_minor": [19700] * 3},
                           {"eligible": 20, "setup_paid_minor": [15000] * 4, "service_paid_minor": [19700] * 2, "setup_agreed_minor": 90000, "setup_waived_minor": 0})
        self.assertEqual((o["control"]["receipts_minor"], o["variant"]["receipts_minor"], o["receipts_difference_minor"], o["monthly_difference_minor"]), (59100, 99400, 40300, -19700))
        self.assertEqual((o["verdict"], o["variant"]["setup_still_owed_minor"]), ("not_established", 30000))


class Safety(unittest.TestCase):
    CREDS = {"STRIPE_SECRET_KEY": "invented-value-1", "GHL_VANTIVE_PIT": "invented-value-2", "SUPABASE_READONLY_URL": "invented-value-3"}

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.dict(os.environ, self.CREDS):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_no_module_can_reach_a_service_or_a_live_helper(self):
        allowed = {"argparse", "calendar", "collections", "csv", "datetime", "decimal", "fractions", "io", "json", "os", "sys", "lib.acquisition", "lib.acquisition.export", "lib.common", "lib.finance",
                   "lib.local_seo.util"}
        for p in [*PACKAGE.glob("*.py"), ROOT / "scripts" / "finance_intel.py"]:
            text = p.read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(text)):
                names = [n.name for n in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
                self.assertLessEqual(set(names), allowed, p.name)
            for word in ("http", "subprocess", "__import__", "eval(", "exec("):
                self.assertNotIn(word, text.lower(), p.name)

    def test_commands_run_with_the_network_cut(self):
        with self.assertRaises(guard.NetworkBlocked), guard.no_network():
            import urllib.request
            urllib.request.urlopen(urllib.request.Request("https://api.stripe.com/v1/refunds", data=b"{}", method="POST"), timeout=2)
        f = str(FIXTURE)
        with tempfile.TemporaryDirectory() as d:
            for args, want in ((("replay", "--fixture", f), 3), (("reconcile", "--offline", "--snapshot", f), 1), (("forecast", "--offline", "--snapshot", f), 1),
                               (("brief", "--offline", "--snapshot", f, "--store", d), 3), (("ops-items", "--snapshot", f), 0), (("schema",), 0)):
                code, out, err = self.cli(*args)
                self.assertEqual((code, err), (want, ""), args)
                json.loads(out)

    def test_missing_snapshot_is_an_error_not_a_refresh(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cli, "HOME", d):
            code, out, err = self.cli("brief", "--offline")
        self.assertEqual((code, json.loads(out)["status"]), (1, "error"))
        self.assertIn("no saved snapshot", err)

    def test_incomplete_billing_exits_one_and_never_becomes_latest(self):
        case = base(contract_items=[item("s", "c")])
        case["sources"]["subscriptions"] = {"complete": False, "reason": "page_limit_with_more_records"}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "snap.json")
            Path(path).write_text(json.dumps(case), encoding="utf-8")
            code, out, _ = self.cli("brief", "--snapshot", path, "--store", d)
            self.assertEqual((code, json.loads(out)["status"]), (1, "partial"))
            self.assertFalse(os.path.exists(os.path.join(d, "latest_success.json")))

    def test_same_input_writes_once_and_wakes_once(self):
        f = str(FIXTURE)
        with tempfile.TemporaryDirectory() as d:
            a, b = (json.loads(self.cli("brief", "--snapshot", f, "--store", d)[1]) for _ in range(2))
            self.assertEqual((a["written"], b["written"], a["run_id"]), (True, False, b["run_id"]))
        items = json.loads(self.cli("ops-items", "--snapshot", f)[1])
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        now = 1800000000
        self.assertEqual(wake.gate(db, "ops", items, now)["wake"], "Operations")
        self.assertIsNone(wake.gate(db, "ops", items, now + 60))

    def test_personal_data_stops_the_save(self):
        case = base(register=[{"client": "someone@example.com", "status": "active", "observed_at": SEEN}])
        with self.assertRaises(EngineError) as caught:
            publish_private.build_files(case, run(case), CFG, "rev", "hash")
        self.assertNotIn("someone", str(caught.exception))

    def test_spreadsheet_cells(self):
        self.assertEqual(publish_private.table(["a"] * 4, [["", "=1+1", -5, None]]), "a,a,a,a\n,'=1+1,-5,\n")

    def test_bad_snapshots_are_refused(self):
        for change in ({"surprise": 1}, {"unit_minor": 1.5}, {"unit_minor": True}, {"state": "lapsed"}, {"interval_count": 0}, {"discount_bps": 10001}, {"observed_at": "2027-01-10T09:00:00"}):
            with self.assertRaises(EngineError, msg=str(change)):
                base(contract_items=[{**item("s", "c"), **change}])

    def test_facts_after_the_cut_off_are_invisible(self):
        c = base(contract_items=[item("s", "c"), item("s", "c", state="canceled", observed_at="2027-01-20T09:00:00Z")])
        self.assertEqual((run(c)["recurring"]["active_minor"], run(c, "2027-01-21")["recurring"]["active_minor"]), (19700, 0))

    def test_one_thing_with_two_versions_at_one_time_stops(self):
        with self.assertRaises(EngineError):
            run(base(contract_items=[item("s", "c"), item("s", "c", 9700)]))

    def test_quiet_when_nothing_needs_a_decision(self):
        inv = {"invoice": "i", "subscription": "s", "customer": "c", "state": "paid", "paid_minor": 19700, "remaining_minor": 0, "latest": True, "observed_at": SEEN}
        self.assertEqual(run(base(mappings=own("c"), contract_items=[item("s", "c")], invoices=[inv]))["actions"], [])

    def test_trial_due_dates(self):
        kinds = lambda end: {a["kind"] for a in run(base(mappings=own("c"), contract_items=[item("s", "c", state="trialing", trial_end=end)]))["actions"]}  # noqa: E731
        self.assertEqual((kinds("2027-01-10"), kinds("2027-01-15"), kinds("2027-02-15")), ({"trial_due"}, {"trial_soon"}, set()))


if __name__ == "__main__":
    unittest.main()
