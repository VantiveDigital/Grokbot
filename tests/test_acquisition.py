"""Acquisition engine: the specification's section 23 to 25 acceptance matrix. Synthetic data only, no network."""
import ast
import contextlib
import copy
import io
import json
import os
import socket
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import acquisition as cli  # noqa: E402
import acquisition_snapshot as snap  # noqa: E402
import wake  # noqa: E402
from lib.acquisition import SCHEMA_VERSION, config, creative, decision, economics, engine, export, feedback, guard, identity, schemas, sources  # noqa: E402
from lib.local_seo.util import EngineError  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "acquisition"
CFG = config.load()
PACKAGE = ROOT / "scripts" / "lib" / "acquisition"


def at(day, hour=12):
    return f"{day}T{hour:02d}:00:00Z"


def req(i, contact, day, business=None, **kw):
    r = {"request_id": f"R{i}", "contact": contact, "channel": "meta", "occurred_at": at(day), "observed_at": at(day), **kw}
    if business:
        r["business"] = business
    return r


def pay(tx, business, minor, day, kind="service", **kw):
    return {"event_id": kw.pop("event", f"E-{tx}"), "transaction_id": tx, "business": business, "type": kind, "amount_minor": minor,
            "state": kw.pop("state", "settled"), "occurred_at": at(day), "observed_at": at(kw.pop("seen", day)), **kw}


def base(**over):
    """A small complete case. January 2027: the 4th is a Monday."""
    c = {"schema": SCHEMA_VERSION, "synthetic": True, "currency": "GBP", "timezone": "Europe/London",
         "window": {"from": "2027-01-04", "to_exclusive": "2027-01-11T00:00:00Z"},
         "sources": {n: {"complete": True} for n in schemas.SOURCES},
         "ads": [{"ad": "A", "adset": "S1"}, {"ad": "B", "adset": "S2"}],
         "delivery": [{"date": "2027-01-04", "ad": "A", "spend_minor": 2000, "collected_at": at("2027-01-06")}],
         "control": {"spend_minor": 2000}, "requests": [], "stages": [], "subscriptions": [], "ledger": [], "platform_events": [], "studies": []}
    c.update(over)
    return schemas.validate(c)


def run(c, known="2027-01-11T00:00:00Z", occurred=None, cfg=CFG):
    return engine.run(copy.deepcopy(c), cfg, known, occurred)


def healthy(**over):
    """Ten paying clients, every ad known, all owner limits set: the only kind of case that may propose an increase."""
    n = 12
    c = base(window={"from": "2027-01-04", "to_exclusive": "2027-04-01T00:00:00Z"},
             delivery=[{"date": "2027-01-04", "ad": "A", "spend_minor": 24000, "collected_at": at("2027-01-06")}], control={"spend_minor": 24000},
             requests=[req(i, f"C{i}", "2027-01-05", f"B{i}", ad="A") for i in range(n)],
             stages=[{"stage_id": f"s{i}", "business": f"B{i}", "stage": "fit_good", "occurred_at": at("2027-01-06")} for i in range(n)],
             subscriptions=[{"business": f"B{i}", "signed": at("2027-01-07"), "service_due": "2027-01-21", "monthly_minor": 19700, "status": "active"} for i in range(n)],
             ledger=[pay(f"P{i}", f"B{i}", 19700, "2027-01-21") for i in range(n)],
             variable_costs_minor=50000, critical_service_failures=0, capacity={"open_slots": 5},
             owner_inputs={"cap": {"amount_minor": 60000, "spent_minor": 20000}, "payback_horizon_days": 60, "contribution_hurdle_minor": 10000},
             limit_inputs={"pay_share": "0.10", "contribution_per_payer_minor": 32000, "per_prospect_cost_minor": 400, "reserve_minor": 600},
             proposal={"spend_minor": 30000, "expected_prospects": 15, "cost_per_prospect_range_minor": [1500, 2500], "signup_share_range": ["0.10", "0.20"]})
    c.update(over)
    return schemas.validate(c)


APRIL = "2027-04-01T00:00:00Z"


class CompanionFixture(unittest.TestCase):
    """Compares with the expected block, which only this test reads."""

    @classmethod
    def setUpClass(cls):
        cls.expected = json.loads((FIX / "acquisition-replay-v2.json").read_text(encoding="utf-8"))["expected"]
        cls.case = sources.load(str(FIX))
        cls.result, cls.events = run(cls.case, cls.case["default_as_of"])

    def test_every_expected_value(self):
        e, f, m = self.expected, self.result["funnel"], self.result["money"]
        self.assertEqual(f["raw_requests"], e["raw_requests"])
        self.assertEqual(f["new_contacts"], e["new_contacts"])
        self.assertEqual(f["new_businesses"], e["new_businesses"])
        self.assertEqual(f["returning_businesses"], e["returning_businesses"])
        self.assertEqual([f["fit"][k] for k in ("verified", "unknown", "poor")],
                         [e["verified_fit_businesses"], e["unknown_fit_businesses"], e["poor_fit_businesses"]])
        new = [r for r in self.result["attribution"]["rows"] if r["status"] == "new"]
        self.assertEqual({r["unit"]: r["ad"] for r in new}, e["ad_by_new_business"])
        self.assertEqual(self.result["attribution"]["coverage"]["ad_linked_share"], e["ad_linked_share"])
        for k in ("signed", "first_service_payers", "service_not_due"):
            self.assertEqual(f[k], e[k], k)
        for k in ("media_spend_minor", "cost_per_new_contact_minor", "cost_per_new_business_minor", "observed_paid_media_cac_minor",
                  "service_gross_minor", "setup_gross_minor", "contribution_minor"):
            self.assertEqual(m[k], e[k], k)
        self.assertEqual(self.result["decision"]["decision"], e["decision"])
        self.assertEqual(self.result["decision"]["blockers"], e["blockers"])

    def test_two_clocks_two_snapshots(self):
        cut = [run(self.case, k, self.case["period_end_exclusive"])[0] for k in ("2027-01-11T00:00:00Z", "2027-01-12T00:00:00Z")]
        self.assertEqual([r["money"]["net_minor"] for r in cut], self.expected["net_by_cutoff_minor"])
        as_known, _ = run(self.case, "2027-01-11T00:00:00Z")
        self.assertEqual((as_known["mode"], cut[1]["mode"]), ("as_known", "restated"))
        self.assertEqual(as_known["money"]["refunds_minor"], 0)

    def test_assist_kept_and_first_ad_not_rewritten(self):
        b1 = next(r for r in self.result["attribution"]["rows"] if r["unit"] == "B1")
        self.assertEqual((b1["ad"], b1["assists"], b1["forms"], len(b1["contacts"])), ("A", ["B"], 3, 2))

    def test_answers_are_never_visible_to_the_engine(self):
        self.assertNotIn("expected", json.dumps(self.case))
        for p in [*PACKAGE.glob("*.py"), ROOT / "scripts" / "acquisition.py"]:
            self.assertNotIn('["expected"]', p.read_text(encoding="utf-8"))

    def test_stages_nobody_recorded_are_unknown(self):
        for k in ("attempted", "reached", "booked", "demo_built"):
            self.assertIsNone(self.result["funnel"][k])


class WorkedExample(unittest.TestCase):
    def test_section_14_numbers(self):
        n = 45
        c = base(window={"from": "2027-01-04", "to_exclusive": "2027-02-01T00:00:00Z"},
                 delivery=[{"date": "2027-01-04", "ad": "A", "spend_minor": 90000}], control={"spend_minor": 90000},
                 requests=[req(i, f"C{i}", "2027-01-05", f"B{i}", ad="A") for i in range(n)],
                 stages=[{"stage_id": f"s{i}", "business": f"B{i}", "stage": "fit_good", "occurred_at": at("2027-01-06")} for i in range(18)],
                 subscriptions=[{"business": f"B{i}", "signed": at("2027-01-07"), "monthly_minor": 19700, "status": "active",
                                 "service_due": "2027-01-15" if i < 4 else "2027-02-10"} for i in range(6)],
                 ledger=[*[pay(f"P{i}", f"B{i}", 19700, "2027-01-15") for i in range(3)], pay("S4", "B4", 15000, "2027-01-08", "setup"),
                         pay("S5", "B5", 15000, "2027-01-08", "setup"), pay("F1", "B0", -5000, "2027-01-20", "refund", original_transaction_id="P0")])
        r, _ = run(c, "2027-02-01T00:00:00Z")
        f, m = r["funnel"], r["money"]
        self.assertEqual([m[k] for k in ("cost_per_new_business_minor", "cost_per_verified_fit_minor", "cost_per_signup_minor", "observed_paid_media_cac_minor")],
                         [2000, 5000, 15000, 30000])
        self.assertEqual((m["service_gross_minor"], m["setup_gross_minor"], m["net_minor"]), (59100, 30000, 84100))
        self.assertEqual(f["payment_states"], {"not_due": 2, "paid": 3, "unresolved": 1})
        self.assertEqual(m["paid_run_rate_minor"], 3 * 19700)  # setup money adds nothing
        self.assertIn("immature", r["decision"]["blockers"])


class Delivery(unittest.TestCase):
    def test_paused_ads_keep_their_spend_and_the_bridge_gap_is_shown(self):
        c = base(ads=[{"ad": "A", "adset": "S1", "status": "PAUSED"}, {"ad": "B", "adset": "S2", "status": "ACTIVE"}],
                 delivery=[{"date": "2027-01-04", "ad": "A", "spend_minor": 5000}, {"date": "2027-01-07", "ad": "B", "spend_minor": 1000}],
                 control={"spend_minor": 6000}, bridge={"active_adsets": ["S2"], "launched_on": "2027-01-07"})
        r, _ = run(c)
        self.assertEqual(r["money"]["media_spend_minor"], 6000)
        self.assertEqual(r["existing_bridge"]["spend_minor"], 1000)

    def test_repeated_pull_uses_latest_revision_only(self):
        c = base(delivery=[{"date": "2027-01-04", "ad": "A", "spend_minor": 1900, "collected_at": at("2027-01-05")},
                           {"date": "2027-01-04", "ad": "A", "spend_minor": 2000, "collected_at": at("2027-01-06")}])
        r, _ = run(c)
        self.assertEqual((r["money"]["media_spend_minor"], r["delivery"]["duplicates_ignored"]), (2000, 1))
        early, _ = run(c, "2027-01-06T00:00:00Z")
        self.assertEqual(early["money"]["media_spend_minor"], 1900)  # what was known that day stays

    def test_gaps_block_scaling(self):
        bad = {"missing page": {"sources": {**base()["sources"], "delivery": {"complete": False, "reason": "page_cursor_repeated"}}},
               "partial day": {"delivery": [{"date": "2027-01-04", "ad": "A", "spend_minor": 2000, "collected_at": at("2027-01-04", 9)}]},
               "missing day": {"sources": {**base()["sources"], "delivery": {"complete": True, "expect_every_day": True}}},
               "unexplained penny": {"control": {"spend_minor": 2001}}, "no control": {"control": None}}
        for name, over in bad.items():
            with self.subTest(name):
                c = base()
                c.update(over)
                r, _ = run(c)
                self.assertIn("delivery_incomplete", r["decision"]["blockers"])
                self.assertEqual((r["status"], r["decision"]["decision"]), ("partial", "hold"))

    def test_no_access_is_not_zero_spend(self):
        r, _ = run(base(delivery=[], sources={**base()["sources"], "delivery": {"complete": False, "reason": "no_access"}}))
        self.assertIsNone(r["money"]["media_spend_minor"])
        self.assertIsNone(r["money"]["cost_per_new_contact_minor"])

    def test_three_forms_do_not_multiply_one_delivery_row(self):
        c = base(requests=[req(i, "C1", "2027-01-04", "B1", ad="A") for i in range(3)])
        self.assertEqual(run(c)[0]["money"]["media_spend_minor"], 2000)

    def test_lead_counters_that_disagree_are_held(self):
        row = {"date": "2027-01-04", "ad": "A", "spend_minor": 2000, "leads": {"lead": 0, "pixel": 2, "onsite": 0}}
        self.assertEqual((sources.daily_rule(row["leads"]), sources.bridge_rule(row["leads"])), (0, 2))
        r, _ = run(base(delivery=[row]))
        self.assertIn("lead_counters_disagree", r["delivery"]["gaps"])
        self.assertEqual(r["decision"]["decision"], "hold")

    def test_clock_change_and_month_end_count_each_uk_day_once(self):
        days = sources.day_spine("2026-10-23", "2026-12-13")
        self.assertEqual((len(days), len(set(days))), (52, 52))
        self.assertIn("2026-10-25", days)
        self.assertEqual(sources.uk_day("2026-10-24T23:30:00Z"), "2026-10-25")  # still summer time
        self.assertEqual(sources.uk_day("2026-10-25T23:30:00Z"), "2026-10-25")  # clocks have changed
        self.assertEqual(sources.uk_day("2026-06-30T23:30:00Z"), "2026-07-01")
        self.assertEqual(cli.cutoff("2026-10-24"), "2026-10-24T23:00:00Z")
        self.assertEqual(cli.cutoff("2026-10-25"), "2026-10-26T00:00:00Z")
        self.assertEqual(sources.uk_week("2027-01-03"), "2026-12-28")
        self.assertEqual(economics.add_month("2027-01-31"), "2027-02-28")

    def test_audit_comparison_by_day(self):
        # (platform, forms) on invented days. Totals nearly agree while fifteen days do not.
        shape = [(3, 0), (3, 0), (0, 1), (2, 1), (1, 2), (1, 2), (0, 1), (0, 1), (1, 2), (2, 1), (0, 1), (3, 2), (2, 3), (2, 3), (0, 1)]
        days = sources.day_spine("2027-01-04", "2027-02-24")
        pairs = dict(zip(days[::3], shape))
        out = sources.form_comparison({d: pairs.get(d, (0, 0))[0] for d in days}, {d: v[1] for d, v in pairs.items()}, days)
        self.assertEqual((out["net"], out["absolute"], out["disagreeing_days"], out["excess_platform"], out["excess_forms"]), (-1, 19, 15, 9, 10))
        gap = sources.form_comparison({}, {}, ["2026-10-23"])
        self.assertEqual((gap["unknown_days"], gap["net"]), (1, 0))  # a missing delivery day is unknown


class IdentityAndAttribution(unittest.TestCase):
    def one(self, r, **over):
        rows = run(base(requests=[r], **over))[0]["attribution"]["rows"]
        return rows[0]

    def test_duplicate_form_and_two_pipeline_records(self):
        r = req(1, "C1", "2027-01-04", "B1", ad="A")
        c = base(requests=[r, dict(r), req(2, "C1", "2027-01-05", "B1", ad="A")],
                 stages=[{"stage_id": f"o{i}", "contact": "C1", "stage": "booked", "occurred_at": at("2027-01-05")} for i in range(2)])
        out, _ = run(c)
        self.assertEqual((out["funnel"]["raw_requests"], out["funnel"]["new_units"], out["funnel"]["booked"]), (2, 1, 1))
        self.assertEqual(out["identity"]["rejected"], {"repeated_transport": 1})

    def test_two_owners_one_paying_business(self):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1", ad="A"), req(2, "C2", "2027-01-05", "B1", ad="B")],
                 subscriptions=[{"business": "B1", "signed": at("2027-01-06"), "service_due": "2027-01-06"}], ledger=[pay("P1", "B1", 19700, "2027-01-06")])
        f = run(c)[0]["funnel"]
        self.assertEqual((f["new_contacts"], f["new_businesses"], f["first_service_payers"]), (2, 1, 1))

    def test_levels_never_claim_more_than_the_evidence(self):
        self.assertEqual(self.one(req(1, "C1", "2027-01-04", ad="A"))["level"], "ad")
        self.assertEqual(self.one(req(1, "C1", "2027-01-04", campaign="K"))["level"], "campaign")
        tag = self.one(req(1, "C1", "2027-01-04", channel="website", click_tag=True))
        self.assertEqual((tag["level"], tag["ad"], tag["channel"]), ("channel", None, "meta"))
        self.assertEqual(self.one(req(1, "C1", "2027-01-04", channel="website", pipeline_label="Facebook"))["level"], "provisional")
        self.assertEqual(self.one(req(1, "C1", "2027-01-04", channel="website"))["level"], "unknown")

    def test_ad_outside_account_or_dates_is_not_credited(self):
        self.assertEqual(self.one(req(1, "C1", "2027-01-04", ad="Z"))["reason"], "ad_not_in_account")
        late = self.one(req(1, "C1", "2027-01-08", ad="A"), ads=[{"ad": "A", "active_to": "2027-01-05"}])
        self.assertEqual((late["ad"], late["reason"]), (None, "ad_not_running_that_day"))

    def test_window_and_last_touch_are_sensitivities_not_the_answer(self):
        c = base(requests=[req(1, "C1", "2027-01-08", channel="website")],
                 touches=[{"touch_id": "T1", "contact": "C1", "channel": "meta", "ad": "A", "occurred_at": at("2026-12-20"), "observed_at": at("2026-12-20")},
                          {"touch_id": "T2", "contact": "C1", "channel": "meta", "ad": "B", "occurred_at": at("2027-01-06"), "observed_at": at("2027-01-06")},
                          {"touch_id": "T3", "contact": "C1", "channel": "meta", "ad": "B", "occurred_at": at("2027-01-09"), "observed_at": at("2027-01-09")}])
        a = run(c)[0]["attribution"]
        self.assertEqual((a["rows"][0]["ad"], a["rows"][0]["assists"]), ("A", ["B"]))
        self.assertEqual(a["sensitivity"]["first_touch_7d"]["changed"], ["C1"])
        self.assertEqual(a["sensitivity"]["last_paid_touch_30d"]["changed"], ["C1"])

    def test_shared_phone_is_a_question_not_a_merge(self):
        c = base(requests=[req(1, "C1", "2027-01-04", phone_key="p"), req(2, "C2", "2027-01-05", phone_key="p")])
        r, _ = run(c)
        self.assertEqual((r["funnel"]["new_units"], r["identity"]["review_pairs"]), (2, [("C1", "C2")]))

    def test_other_location_and_guessed_links_are_refused(self):
        c = base(location="L1", requests=[req(1, "C1", "2027-01-04", location="L1"), req(2, "C2", "2027-01-04", location="L2")],
                 links=[{"contact": "C1", "business": "B1", "basis": "same_name"}])
        people = identity.resolve(c)
        self.assertEqual((len(people["requests"]), people["business_of"]), (1, {}))
        self.assertEqual(people["rejected"], {"other_location": 1, "unverified_link": 1})

    def test_two_businesses_claiming_one_contact_stop_the_decision(self):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1")], links=[{"contact": "C1", "business": "B2", "basis": "client_contact_id"}])
        self.assertIn("identity_conflict", run(c)[0]["decision"]["blockers"])

    def test_old_request_and_old_client_are_not_new(self):
        c = base(requests=[req(1, "C1", "2026-12-01"), req(2, "C1", "2027-01-05"), req(3, "C2", "2027-01-05", "B2")],
                 subscriptions=[{"business": "B2", "signed": at("2026-11-01")}])
        f = run(c)[0]["funnel"]
        self.assertEqual((f["new_units"], f["first_asked_before_window"], f["returning_businesses"]), (0, 1, 1))

    def test_test_rows_are_excluded_and_counted(self):
        f = run(base(requests=[req(1, "C1", "2027-01-04", test=True)]))[0]["funnel"]
        self.assertEqual((f["raw_requests"], f["tests_excluded"]), (0, 1))


class Money(unittest.TestCase):
    def ledger(self, *rows):
        return economics.ledger(base(ledger=list(rows)))

    def test_duplicate_event_and_partial_refund(self):
        b = self.ledger(pay("P1", "B1", 19700, "2027-01-05"), pay("P1", "B1", 19700, "2027-01-05", event="again"),
                        pay("F1", "B1", -5000, "2027-01-06", "refund", original_transaction_id="P1"))
        self.assertEqual((b["gross"]["service"], b["net_total"], b["duplicates_ignored"]), (19700, 14700, 1))

    def test_full_refund_is_reversed_but_remembered(self):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1")], subscriptions=[{"business": "B1", "signed": at("2027-01-05"), "service_due": "2027-01-05"}],
                 ledger=[pay("P1", "B1", 19700, "2027-01-05"), pay("F1", "B1", -19700, "2027-01-06", "refund", original_transaction_id="P1")])
        r, _ = run(c)
        self.assertEqual((r["funnel"]["first_service_payers"], r["funnel"]["payment_states"]), (0, {"refunded": 1}))
        self.assertEqual(r["money"]["service_gross_minor"], 19700)

    def test_trial_zero_is_a_signup_without_cash(self):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1")], stages=[{"stage_id": "w", "business": "B1", "stage": "won", "occurred_at": at("2027-01-05")}],
                 subscriptions=[{"business": "B1", "signed": at("2027-01-05"), "service_due": "2027-01-19"}], ledger=[pay("P0", "B1", 0, "2027-01-05")])
        r, _ = run(c)
        self.assertEqual((r["funnel"]["signed"], r["funnel"]["first_service_payers"], r["money"]["service_gross_minor"]), (1, 0, 0))
        self.assertIsNone(r["money"]["observed_paid_media_cac_minor"])  # nobody has paid: not zero, not infinite

    def test_setup_is_cash_not_recurring(self):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1")], subscriptions=[{"business": "B1", "signed": at("2027-01-05"), "service_due": "2027-01-19", "monthly_minor": 19700}],
                 ledger=[pay("S1", "B1", 15000, "2027-01-05", "setup")])
        r, _ = run(c)
        self.assertEqual((r["money"]["setup_gross_minor"], r["money"]["paid_run_rate_minor"], r["funnel"]["first_service_payers"]), (15000, 0, 0))

    def test_uncertain_money_stays_out(self):
        self.assertEqual(self.ledger(pay("T1", "B1", 19700, "2027-01-05", state="pending"))["gross"]["service"], 0)
        self.assertIsNone(self.ledger(pay("F1", "B1", -100, "2027-01-05", "refund", original_transaction_id="nope"))["net_total"])
        self.assertIn("transaction_conflict", self.ledger(pay("P1", "B1", 1, "2027-01-05"), pay("P1", "B1", 2, "2027-01-05", event="x"))["gaps"])
        self.assertIn("payment_in_other_currency", self.ledger(pay("P1", "B1", 1, "2027-01-05", currency="USD"))["gaps"])

    def test_late_payment_leaves_the_earlier_view_alone(self):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1")], subscriptions=[{"business": "B1", "signed": at("2027-01-05"), "service_due": "2027-01-05"}])
        before, _ = run(c, "2027-01-09T00:00:00Z")
        c["ledger"] = [pay("P1", "B1", 19700, "2027-01-08", seen="2027-01-10")]
        self.assertEqual(run(c, "2027-01-09T00:00:00Z")[0], before)
        self.assertEqual(run(c)[0]["funnel"]["first_service_payers"], 1)

    def test_early_cancellation_stays_in_the_retention_denominator(self):
        c = base(window={"from": "2027-01-04", "to_exclusive": APRIL}, requests=[req(1, "C1", "2027-01-04", "B1"), req(2, "C2", "2027-01-04", "B2")],
                 subscriptions=[{"business": "B1", "signed": at("2027-01-05"), "service_due": "2027-01-06"},
                                {"business": "B2", "signed": at("2027-01-05"), "service_due": "2027-01-06", "cancelled_at": at("2027-01-20")}],
                 ledger=[pay("P1", "B1", 19700, "2027-01-06"), pay("P2", "B1", 19700, "2027-02-06"), pay("P3", "B2", 19700, "2027-01-06")])
        self.assertEqual(run(c, APRIL)[0]["funnel"]["second_payment"], {"eligible": 2, "paid": 1})

    def test_later_facts_do_not_reach_an_earlier_view(self):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1")], ledger=[pay("P1", "B1", 19700, "2027-01-06")],
                 subscriptions=[{"business": "B1", "signed": at("2027-01-05"), "service_due": "2027-01-06", "monthly_minor": 19700,
                                 "cancelled_at": at("2027-01-09"), "status": "cancelled"}],
                 control={"spend_minor": 2000, "reach": 5, "collected_at": at("2027-01-09")})
        early, late = run(c, "2027-01-08T00:00:00Z")[0], run(c)[0]
        self.assertEqual((early["money"]["paid_run_rate_minor"], late["money"]["paid_run_rate_minor"]), (19700, 0))
        self.assertEqual((early["reach"], late["reach"]), (None, 5))
        self.assertIn("no_control_total", early["delivery"]["gaps"])

    def test_cancelled_before_paying_is_its_own_state(self):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1")],
                 subscriptions=[{"business": "B1", "signed": at("2027-01-04"), "service_due": "2027-01-20", "cancelled_at": at("2027-01-06")}])
        self.assertEqual(run(c)[0]["funnel"]["payment_states"], {"cancelled": 1})

    def test_budget_limits_from_the_specification(self):
        self.assertEqual(economics.media_limit("0.10", 32000, 400, 600), 2200)
        self.assertEqual(economics.media_limit("0.07", 32000, 400, 600), 1240)
        self.assertEqual(economics.per(42000, 21), 2000)
        self.assertIsNone(economics.media_limit("0.10", None, 400, 600))
        self.assertEqual(economics.capacity_ceiling(2, "0.20", 1500), 15000)
        plan = decision.scenarios({"spend_minor": 6000 * 7, "signup_share_range": ["0.10", "0.20"], "cost_per_prospect_range_minor": [2000]}, 2)
        self.assertEqual((plan["prospects"]["central"], plan["setups"]["low"], plan["setups"]["high"], plan["fits_capacity"]), (21.0, 2, 5, False))
        self.assertEqual(economics.setup_slots(20, 8, 2, 4, 3), 2)
        self.assertEqual(economics.split_fee(30000, 2), [15000, 15000])


class Events(unittest.TestCase):
    def rows(self, stages=(), sent=(), **over):
        c = base(requests=[req(1, "C1", "2027-01-04", "B1")], links=[{"contact": "C1", "business": "B1", "basis": "client_contact_id"}],
                 stages=[{"stage_id": str(i), "contact": "C1", "stage": s, **({"occurred_at": at(d)} if d else {})} for i, (s, d) in enumerate(stages)],
                 platform_events=[{"contact": "C1", "event": e, "sent_at": at(d)} for e, d in sent], **over)
        result, events = run(c)
        self.assertEqual(events["summary"]["transmitted"], 0)
        return result, {r["old_event"] or r["proposed_milestone"]: r for r in events["rows"]}

    def test_booking_then_later_poor_rating(self):
        result, ev = self.rows([("booked", "2027-01-05"), ("fit_poor", "2027-01-08")], [("LeadQualified", "2027-01-06")])
        self.assertEqual((ev["LeadQualified"]["category"], ev["LeadQualified"]["proposed_milestone"]), ("later_evidence", None))
        self.assertEqual(result["funnel"]["fit"]["verified"], 0)

    def test_other_qualification_orders(self):
        self.assertEqual(self.rows([("fit_poor", "2027-01-05")], [("LeadQualified", "2027-01-06")])[1]["LeadQualified"]["category"], "preventable_mismatch")
        self.assertEqual(self.rows([("booked", "2027-01-05")], [("LeadQualified", "2027-01-06")])[1]["LeadQualified"]["category"], "booking_only")
        self.assertEqual(self.rows([("fit_poor", None)], [("LeadQualified", "2027-01-06")])[1]["LeadQualified"]["category"], "timing_unknown")
        self.assertEqual(self.rows([("fit_good", "2027-01-05")], [("LeadQualified", "2027-01-06")])[1]["LeadQualified"]["category"], "supported")
        self.assertEqual(self.rows([("fit_good", None), ("fit_poor", None)])[0]["funnel"]["fit"]["conflict"], 1)

    def test_won_does_not_invent_contact_or_cash(self):
        _, ev = self.rows([("won", "2027-01-05")], [("LeadContacted", "2027-01-05"), ("Purchase", "2027-01-05")],
                          subscriptions=[{"business": "B1", "signed": at("2027-01-05"), "service_due": "2027-01-19"}])
        self.assertEqual(ev["LeadContacted"]["category"], "no_evidence")
        self.assertEqual((ev["Purchase"]["category"], ev["Purchase"]["proposed_milestone"]), ("signup_not_payment", "signup"))

    def test_records_not_loaded_are_not_checked_rather_than_missing(self):
        src = {**base()["sources"], "ledger": {"complete": False}, "stages": {"complete": True, "covers": ["fit_poor"]}}
        _, ev = self.rows((), [("LeadContacted", "2027-01-05"), ("LeadQualified", "2027-01-05"), ("Purchase", "2027-01-05")], sources=src)
        self.assertEqual({e["category"] for e in ev.values()}, {"not_checked"})

    def test_batch_count_cannot_confirm_each_event(self):
        self.assertEqual([feedback.batch_state(3, n) for n in (3, 2, None)], ["acknowledged", "uncertain", "uncertain"])
        self.assertEqual(feedback.batch_state(3, 0, error=True), "rejected")

    def test_ids_follow_the_business_fact(self):
        self.assertEqual(feedback.event_id("t", "B1", "paid", "x"), feedback.event_id("t", "B1", "paid", "x"))
        self.assertNotEqual(feedback.event_id("t", "B1", "paid", "x"), feedback.event_id("t", "B1", "paid", "y"))

    def test_policies_side_by_side(self):
        c = base(requests=[req(1, "C1", "2027-01-04"), req(2, "C2", "2027-01-04"), req(3, "C3", "2027-01-04")],
                 stages=[{"stage_id": "1", "contact": "C1", "stage": "booked", "occurred_at": at("2027-01-05")},
                         {"stage_id": "2", "contact": "C1", "stage": "fit_poor", "occurred_at": at("2027-01-07")},
                         {"stage_id": "3", "contact": "C2", "stage": "fit_good", "occurred_at": at("2027-01-05")}])
        p = run(c)[1]["policies"]
        self.assertEqual((p["existing"]["qualified"], p["existing"]["later_rated_poor"]), (2, 1))
        self.assertEqual((p["strict"]["qualified"], p["strict"]["later_rated_poor"], p["strict"]["median_delay_hours"]), (1, 0, 24.0))


class Decisions(unittest.TestCase):
    def blocked(self, **over):
        return run(healthy(**over), APRIL)[0]["decision"]

    def test_clear_gates_give_a_ceiling_not_an_action(self):
        d = self.blocked()
        self.assertEqual((d["decision"], d["blockers"], d["missing_inputs"]), ("review_increase", [], []))
        self.assertEqual(d["ceiling_minor"], min(40000, 30000, 37500))
        self.assertIsNone(d["ad_winner"])

    def test_each_gate_holds_on_its_own(self):
        src = healthy()["sources"]
        owner = healthy()["owner_inputs"]
        for blocker, over in {
            "no_setup_slots": {"capacity": {"open_slots": 0}},
            "frozen_test": {"studies": [{"id": "x", "active": True}]},
            "study_state_unknown": {"sources": {**src, "studies": {"complete": False, "reason": "lookup_failed"}}},
            "outcomes_incomplete": {"sources": {**src, "ledger": {"complete": False}}},
            "service_failures": {"critical_service_failures": 1},
            "unknown_costs": {"variable_costs_minor": None},
            "over_owner_cap": {"owner_inputs": {**owner, "cap": {"amount_minor": 100, "spent_minor": 200}}},
            "economics_below_hurdle": {"limit_inputs": {"pay_share": "0.01", "contribution_per_payer_minor": 32000, "per_prospect_cost_minor": 400, "reserve_minor": 600}},
        }.items():
            with self.subTest(blocker):
                d = self.blocked(**over)
                self.assertEqual((d["decision"], d["ceiling_minor"]), ("hold", None))
                self.assertIn(blocker, d["blockers"])

    def test_headroom_without_room_to_deliver(self):
        d = self.blocked(capacity={"open_slots": 2})
        self.assertEqual((d["decision"], d["scenario"]["fits_capacity"]), ("hold", False))

    def test_missing_owner_limits_mean_no_number(self):
        d = self.blocked(owner_inputs={})
        self.assertEqual((d["decision"], d["ceiling_minor"], d["first_reason"]), ("hold", None, "owner_inputs_missing"))
        self.assertTrue({"spend_cap", "payback_horizon_days", "contribution_hurdle_minor"} <= set(d["missing_inputs"]))

    def test_over_cap_is_urgent_and_still_only_a_message(self):
        d = self.blocked(owner_inputs={**healthy()["owner_inputs"], "cap": {"amount_minor": 100, "spent_minor": 200}})
        self.assertTrue(d["urgent"])
        self.assertEqual(d["first_reason"], "over_owner_cap")

    def test_campaign_budget_gets_no_ad_set_advice(self):
        self.assertTrue(any("campaign" in n for n in self.blocked(budget_level="campaign")["notes"]))

    def test_zero_platform_leads_with_real_forms_points_at_tracking(self):
        days = sources.day_spine("2027-01-04", "2027-01-10")
        c = base(delivery=[{"date": d, "ad": "A", "spend_minor": 1000, "leads_stored": 0, "collected_at": at("2027-01-10", 23) if d < "2027-01-10" else "2027-01-11T06:00:00Z"} for d in days],
                 control={"spend_minor": 7000}, requests=[req(1, "C1", "2027-01-08", click_tag=True)])
        self.assertIn("signal_health", run(c, "2027-01-12T00:00:00Z")[0]["decision"]["blockers"])

    def test_forms_on_meta_are_left_out_of_the_website_comparison(self):
        c = base(ads=[{"ad": "A", "lead_path": "meta_instant_form"}, {"ad": "B", "lead_path": "website_form"}],
                 delivery=[{"date": "2027-01-04", "ad": "A", "spend_minor": 1000, "leads_stored": 3}, {"date": "2027-01-04", "ad": "B", "spend_minor": 1000, "leads_stored": 1}],
                 aggregates={"tagged_forms_by_day": {"2027-01-04": 1}})
        r, _ = run(c)
        self.assertEqual((r["form_comparison"]["net"], r["form_comparison"]["website_only"]["net"]), (3, 0))
        self.assertEqual(r["lead_paths"]["website_form"]["cost_per_platform_lead_minor"], 1000)

    def test_people_unknown_stays_unknown(self):
        c = base(aggregates={"tagged_forms_by_day": {"2027-01-04": 3}}, sources={**base()["sources"], "requests": {"complete": False}})
        c.pop("requests")
        r, _ = run(c)
        self.assertIsNone(r["funnel"]["new_businesses"])
        self.assertIsNone(r["money"]["cost_per_signup_minor"])
        self.assertIsNone(r["attribution"]["coverage"]["new"])
        self.assertEqual(r["money"]["media_spend_minor"], 2000)
        self.assertIn("unknown", export.brief_md(c, r, run(c)[1]))


class Creative(unittest.TestCase):
    def test_no_written_permission_no_testimonial(self):
        full = {f: "x" for f in creative.PROOF_FIELDS}
        self.assertFalse(creative.proof_status(None)["usable"])
        self.assertFalse(creative.proof_status({**full, "permission": "verbal"})["usable"])
        self.assertTrue(creative.proof_status({**full, "permission": "written"})["usable"])

    def test_fortnight_is_too_short(self):
        f = creative.feasibility(42, 52, 14, 0.2, 0.3)
        self.assertEqual(round(f["actions_expected_in_test"]), 11)
        self.assertFalse(f["feasible"])
        self.assertEqual(f["needed_per_arm"], 291)  # standard two-proportion result, 80% power, 5% two-sided

    def test_allocation_is_stable_and_balanced(self):
        got = [creative.allocate("setup-fee", f"B{i}", ["control", "split"]) for i in range(2000)]
        self.assertEqual(got, [creative.allocate("setup-fee", f"B{i}", ["split", "control"]) for i in range(2000)])
        self.assertAlmostEqual(got.count("split") / 2000, 0.5, delta=0.04)

    def test_offers_wait_for_mature_groups(self):
        a = {"eligible": 40, "contribution_60d_minor": 400000, "mature": True}
        self.assertEqual(economics.compare_offers(a, {**a, "mature": False})["verdict"], "pending")
        self.assertEqual(economics.compare_offers(a, {**a, "contribution_60d_minor": 440000})["difference_minor"], 1000)

    def test_only_the_opening_changes_in_the_first_test(self):
        a = next(c for c in creative.CARDS if c["id"] == "A")
        self.assertEqual(a["hook"], "Which jobs would you like more of in your area?")
        self.assertEqual((a["evidence"], a["cta"]), ("Same as control.", "Same as control."))


class Contracts(unittest.TestCase):
    def test_bad_rows_are_rejected(self):
        for over in ({"requests": [{"request_id": "R1"}]}, {"delivery": [{"date": "2027-01-04", "ad": "A", "spend_minor": 20.0}]},
                     {"requests": [req(1, "C1", "2027-01-04", phone="07000 000000")]}, {"requests": [{**req(1, "C1", "2027-01-04"), "occurred_at": "2027-01-04T12:00:00"}]},
                     {"stages": [{"stage_id": "1", "contact": "C", "stage": "sort_of_interested"}]}):
            with self.assertRaises(EngineError):
                base(**over)
        with self.assertRaises(EngineError):
            schemas.upgrade({"schema": "something.else"})

    def test_older_snapshot_shape_still_loads(self):
        self.assertEqual(sources.load(str(FIX))["schema"], SCHEMA_VERSION)
        self.assertEqual(schemas.upgrade(base())["schema"], SCHEMA_VERSION)

    def test_unknown_config_key_is_refused(self):
        with self.assertRaises(ValueError):
            config.load({"min_mature": 1})


class Safety(unittest.TestCase):
    CREDS = {k: "fake-secret-value-123" for k in ("META_ACCESS_TOKEN", "STRIPE_SECRET_KEY", "GHL_VANTIVE_PIT", "SUPABASE_CONNECTION_STRING",
                                                 "SUPABASE_READONLY_URL", "WHATSAPP_TOKEN", "OPENROUTER_API_KEY")}

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_every_command_works_with_the_network_cut_and_credentials_present(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, self.CREDS), \
                mock.patch.object(socket, "socket", side_effect=AssertionError("a socket was created")):
            f = str(FIX / "acquisition-replay-v2.json")
            for args in (("replay", "--fixture", str(FIX)), ("reconcile", "--offline", "--snapshot", f), ("shadow-events", "--offline", "--snapshot", f),
                         ("brief", "--offline", "--snapshot", f, "--store", d)):
                code, out, err = self.cli(*args)
                self.assertEqual(code, 3, (args, err))
                json.loads(out)
                self.assertNotIn("fake-secret", out + err)
            self.assertEqual(self.cli("ops-items", "--offline", "--snapshot", f)[0], 0)

    def test_an_unauthorised_write_fails_even_with_credentials(self):
        import http.client
        import urllib.request
        targets = ("https://graph.facebook.com/v23.0/act_1/campaigns", "https://api.stripe.com/v1/refunds",
                   "https://services.leadconnectorhq.com/conversations/messages", "https://graph.facebook.com/v23.0/1/messages")
        with mock.patch.dict(os.environ, self.CREDS), guard.no_network():
            for url in targets:
                with self.assertRaises(guard.NetworkBlocked):
                    urllib.request.urlopen(urllib.request.Request(url, data=b"{}", method="POST"), timeout=2)
            with self.assertRaises(guard.NetworkBlocked):
                http.client.HTTPSConnection("api.stripe.com", timeout=2).connect()
            for call in (lambda s: s.connect(("127.0.0.1", 9)), lambda s: s.connect_ex(("127.0.0.1", 9)), lambda s: s.sendto(b"x", ("127.0.0.1", 9))):
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.addCleanup(s.close)
                with self.assertRaises(guard.NetworkBlocked):
                    call(s)

    def test_no_module_can_reach_a_client_library_or_a_live_helper(self):
        allowed = {"argparse", "ast", "collections", "contextlib", "csv", "datetime", "decimal", "hashlib", "io", "json", "math", "os", "re", "shutil",
                   "socket", "statistics", "sys", "tempfile", "lib.acquisition", "lib.common", "lib.local_seo.util"}
        for p in [*PACKAGE.glob("*.py"), ROOT / "scripts" / "acquisition.py"]:
            for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names = [n.name for n in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names = [node.module]
                else:
                    continue
                self.assertLessEqual(set(names), allowed, p.name)
                if "socket" in names:
                    self.assertEqual(p.name, "guard.py")
            self.assertNotIn("http", p.read_text(encoding="utf-8").replace("https://", "http").lower(), p.name)

    def test_unchanged_replay_writes_once_and_wakes_once(self):
        f = str(FIX / "acquisition-replay-v2.json")
        with tempfile.TemporaryDirectory() as d:
            first = json.loads(self.cli("brief", "--offline", "--snapshot", f, "--store", d)[1])
            second = json.loads(self.cli("brief", "--offline", "--snapshot", f, "--store", d)[1])
            self.assertEqual((first["written"], second["written"], first["run_id"]), (True, False, second["run_id"]))
            names = sorted(os.listdir(os.path.join(d, "runs", first["run_id"])))
            self.assertEqual(names, ["attribution.csv", "brief.md", "event_diff.json", "experiments.md", "funnel.json", "manifest.json"])
        items = json.loads(self.cli("ops-items", "--offline", "--snapshot", f)[1])
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table seen (key text primary key, at integer)")
        now = datetime(2027, 1, 11, 12, tzinfo=timezone.utc).timestamp()
        self.assertEqual(wake.gate(db, "ops", items, now)["wake"], "Operations")
        self.assertIsNone(wake.gate(db, "ops", items, now + 60))

    def test_partial_run_never_replaces_the_last_good_one(self):
        with tempfile.TemporaryDirectory() as d:
            good = base()
            cli.save(good, *run(good), CFG, d)
            before = Path(d, "latest_success.json").read_text()
            bad = base(control={"spend_minor": 1})
            man, saved = cli.save(bad, *run(bad, "2027-01-12T00:00:00Z"), CFG, d)
            self.assertEqual((man["status"], saved["written"]), ("partial", True))
            self.assertEqual(Path(d, "latest_success.json").read_text(), before)

    def test_saving_is_refused_when_private_data_leaks(self):
        for text in ("a.person@example.com", "07700 900123", "+447700900123", "fb.1.1700000000000.abc", "sk_live_abc123"):
            self.assertTrue(export.personal_data(text), text)
        self.assertEqual(export.personal_data("51234567890123 2027-01-13T00:00:00Z 412.50 c_0712345678901234"), [])
        c = base(ads=[{"ad": "A", "label": "Call 07700 900123"}])
        with tempfile.TemporaryDirectory() as d, self.assertRaises(EngineError) as e:
            cli.save(c, *run(c), CFG, d)
        self.assertNotIn("900123", str(e.exception))

    def test_errors_do_not_print_records(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "s.json")
            p.write_text('{"schema": "x", "requests": "07700 900123"', encoding="utf-8")
            code, out, err = self.cli("brief", "--offline", "--snapshot", str(p))
        self.assertEqual(code, 1)
        self.assertNotIn("900123", out + err)

    def test_fixture_is_synthetic_and_clean(self):
        for p in FIX.iterdir():
            text = p.read_text(encoding="utf-8")
            self.assertTrue(json.loads(text)["synthetic"])
            self.assertEqual(export.personal_data(text), [])


class FakeCursor:
    def __init__(self, read_only="on"):
        self.read_only, self.sql = read_only, []

    def execute(self, sql, args=()):
        self.sql.append(sql)

    def fetchone(self):
        return (self.read_only,)

    def fetchall(self):
        t = datetime(2027, 1, 4, 12, tzinfo=timezone.utc)
        s = self.sql[-1]
        if "meta_insights_daily" in s:
            return [(t.date(), "A", "S1", "K1", "Ad A", 2000, 100, 5, 1, datetime(2027, 1, 6, tzinfo=timezone.utc))]
        if "call_requests" in s:
            return [(1, "ghl-contact-1", True, "phonehash", t), (2, "test", False, "other", t), (3, None, False, "third", t)]
        return [("ghl-contact-1", "poor", t)] if "lead_ratings" in s else [("ghl-contact-1", "LeadQualified", t)]


class Snapshot(unittest.TestCase):
    def test_select_only_and_opaque(self):
        cur = FakeCursor()
        rows, end = snap.read(cur, "2027-01-04", "2027-01-04")
        c = snap.build(rows, "2027-01-04", end, "salt", datetime(2027, 1, 7, tzinfo=timezone.utc))
        for sql in cur.sql[1:]:
            self.assertRegex(sql, r"^select ")
            for banned in (";", "insert", "update ", "delete", "first_name", "ip_hash", "user_agent", "fbp"):
                self.assertNotIn(banned, sql)
        self.assertNotIn("ghl-contact-1", json.dumps(c))
        r, ev = run(c, "2027-01-07T00:00:00Z")
        self.assertEqual((r["funnel"]["raw_requests"], r["funnel"]["tests_excluded"], r["identity"]["requests_without_contact"]), (2, 1, 1))
        self.assertIsNone(r["funnel"]["signed"])
        self.assertEqual(ev["summary"]["categories"], {"preventable_mismatch": 1})
        self.assertEqual(r["status"], "partial")

    def test_writable_connection_is_refused(self):
        cur = FakeCursor("off")
        with self.assertRaises(EngineError):
            snap.read(cur, "2027-01-04", "2027-01-04")
        self.assertEqual(len(cur.sql), 1)

    def test_only_the_read_only_setting_is_used(self):
        with mock.patch.dict(os.environ, {"SUPABASE_CONNECTION_STRING": "x"}), contextlib.redirect_stderr(io.StringIO()):
            os.environ.pop("SUPABASE_READONLY_URL", None)
            self.assertEqual(snap.main(["--from", "2027-01-04", "--to", "2027-01-04"]), 1)
        self.assertNotIn("acquisition_snapshot", (ROOT / "scripts" / "acquisition.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
