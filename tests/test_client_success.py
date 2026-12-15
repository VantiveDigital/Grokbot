"""Client success: the brief's minimum cases and offline missed-call scenarios. Synthetic data only."""
import copy
import json
import sqlite3
import sys
import unittest
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import client_success  # noqa: E402
import collect_evidence  # noqa: E402
import wake  # noqa: E402
from client_stats import drop_flag, window  # noqa: E402
from lib import drafts, success  # noqa: E402
from report_due import no_sunday, schedule  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "client_success"
NOW = success.when("2026-12-14T19:00:00+00:00")


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def build(change=None, labels="default", promises=None, now=NOW):
    evidence = load("evidence.json")
    if change:
        change(evidence)
    return success.build(evidence, load("labels.json") if labels == "default" else labels, promises, now)


def types(record):
    return [i["type"] for i in record["issues"]]


class Expected(unittest.TestCase):
    def test_fixture_matches_expected_output(self):
        r = build()
        got = {"totals": r["enquiries"]["totals"], "issues": [[i["priority"], i["type"]] for i in r["issues"]],
               "groundwork_send": r["calendar"]["groundwork_send"], "planning_date": r["calendar"]["planning_date"]}
        self.assertEqual(got, load("expected.json"))

    def test_same_input_same_record(self):
        self.assertEqual(build(), build())


class Case1Identity(unittest.TestCase):
    def test_similar_names_never_join(self):
        def wrong_account(e):
            e["ghl"]["location_id"] = "loc-of-sample-removals-ltd"
        r = build(wrong_account)
        self.assertTrue(r["held"])
        self.assertEqual(types(r), ["identity_conflict"])
        for key in ("enquiries", "observations", "reviews", "maps"):
            self.assertNotIn(key, r)
        self.assertEqual(drafts.monthly_draft(r, "Sam")[0], None)

    def test_each_source_id_is_checked(self):
        for source, field in (("google", "gbp_location_id"), ("stripe", "subscription_id"), ("groundwork", "client_id")):
            r = build(lambda e: e[source].update({field: "someone-else"}))
            self.assertTrue(r["held"], source)


class Case2Counting(unittest.TestCase):
    def test_form_chat_and_repeat_call_are_one_job(self):
        t = build()["enquiries"]["totals"]
        self.assertEqual(t, {"genuine": 1, "repeat": 3, "other": 1, "outside_scope": 0, "uncertain": 1, "raw": 6})
        self.assertEqual(sum(t[k] for k in t if k != "raw"), t["raw"])

    def test_new_job_counts_again_only_when_verified(self):
        labels = load("labels.json")
        labels["e3"] = dict(labels["home"], new_job=True)
        self.assertEqual(build(labels=labels)["enquiries"]["totals"]["genuine"], 2)

    def test_returning_contact_after_the_window_needs_a_check(self):
        events = [{"id": "a", "at": "2026-12-01T10:00:00+00:00", "contact": "x", "type": "call", "direction": "inbound"},
                  {"id": "b", "at": "2026-12-10T10:00:00+00:00", "contact": "x", "type": "form", "direction": "inbound"}]
        labels = {"x": {"category": "genuine", "reason": "house move"}}
        self.assertEqual([r["category"] for r in success.classify(events, labels)["ledger"]], ["genuine", "uncertain"])
        labels["b"] = {"category": "genuine", "new_job": True}
        self.assertEqual(success.classify(events, labels)["totals"]["genuine"], 2)

    def test_unlabelled_is_never_genuine_and_reprocessing_is_stable(self):
        events = load("evidence.json")["ghl"]["events"]
        a, b = success.classify(events), success.classify(events + events)
        self.assertEqual(a["totals"]["genuine"], 0)
        self.assertEqual(a["ledger"], b["ledger"])


class Case3MissingData(unittest.TestCase):
    def test_no_ghl_is_unknown_and_google_is_kept(self):
        r = build(lambda e: e.update(ghl={"error": "HTTP 401", "collected_at": e["stripe"]["collected_at"]}))
        self.assertIsNone(r["enquiries"])
        values = {o["metric"]: o for o in r["observations"]}
        self.assertIsNone(values["inbound_calls"]["value"])
        self.assertEqual(values["inbound_calls"]["completeness"], "unknown")
        self.assertEqual(values["profile_views"]["value"], 92)
        self.assertIn("data_gap", types(r))

    def test_capped_data_is_unknown(self):
        r = build(lambda e: e["ghl"].update(limits_hit=["conversations capped at 100"]))
        self.assertIsNone(r["enquiries"])

    def test_every_observation_has_the_contract_fields(self):
        keys = {"client_ref", "source", "source_record_ref", "metric", "unit", "period_start", "period_end",
                "collected_at", "value", "completeness", "error"}
        for o in build()["observations"]:
            self.assertEqual(set(o), keys)


class Case4Thresholds(unittest.TestCase):
    def test_ten_to_seven_flags_two_to_one_does_not(self):
        self.assertTrue(drop_flag("calls", "calls", window(7, 10)))
        self.assertIsNone(drop_flag("calls", "calls", window(1, 2)))


class Case5Calendar(unittest.TestCase):
    def test_sunday_moves_to_saturday(self):
        self.assertEqual(no_sunday(date(2027, 1, 3)), date(2027, 1, 2))
        _, events = schedule(date(2027, 1, 8), date(2026, 11, 1), date(2026, 12, 30), 14)
        report = next(e for e in events if e["kind"] == "monthly_report" and e["payment"] == "2027-01-08")
        self.assertEqual(report["date"], "2027-01-02")

    def test_twenty_seven_days_live_holds_the_first_report(self):
        def late_start(e):
            e["groundwork"]["reporting"].update(reports_since="2026-11-19", live_since="2026-11-19")
        r = build(late_start)
        self.assertEqual(r["calendar"]["days_live_on_send"], 27)
        self.assertIn("under 28 days live on the send date", r["calendar"]["blocked"])
        self.assertNotIn("report_due", types(r))


class Case6Delivery(unittest.TestCase):
    def test_prepared_without_a_send_log_is_unconfirmed(self):
        later = success.when("2026-12-17T09:00:00+00:00")

        def prepared(e):
            e["groundwork"]["reporting"]["prepared"] = "2026-12-16T18:00:00+00:00"
            for block in ("groundwork", "stripe", "ghl", "google", "site"):
                e[block]["collected_at"] = later.isoformat()
        r = build(prepared, now=later)
        self.assertIsNone(r["delivery"]["sent"])
        self.assertIn("delivery_unconfirmed", types(r))
        self.assertNotIn("report_due", types(r))

    def test_last_months_report_does_not_hide_this_one(self):
        r = build(lambda e: e["groundwork"]["reporting"].update(sends=[{"at": "2026-11-12T18:00:00+00:00"}]))
        self.assertIn("report_due", types(r))


class Case7Maps(unittest.TestCase):
    def test_changed_radius_or_term_is_a_new_baseline(self):
        for change in (lambda s: s.update(radius_km=8.0),
                       lambda s: s.update(terms={"man and van sampletown": s["terms"]["removals sampletown"]})):
            scans = load("evidence.json")["groundwork"]["scans"]
            change(scans[-1])
            row = success.compare_maps(scans)[0]
            self.assertEqual(row["status"], "new_baseline")
            self.assertNotIn("change_points", row)

    def test_failed_lookups_suppress_the_comparison(self):
        scans = load("evidence.json")["groundwork"]["scans"]
        for point in scans[-1]["terms"]["removals sampletown"][:10]:
            point["error"] = "timeout"
        self.assertEqual(success.compare_maps(scans)[0]["status"], "incomplete")

    def test_one_point_is_not_top_three(self):
        r = build()
        self.assertEqual(r["maps"][0]["now"]["top3"], 1)
        text = drafts.monthly_draft(r, "Sam")[0]
        self.assertIn("from 49 places around Sampletown", text)
        self.assertIn("At one of those places, you were among the first three businesses shown.", text)
        self.assertNotIn("/49", text)


class Case8Handoff(unittest.TestCase):
    def test_no_duplicate_alert_and_unresolved_issue_is_recoverable(self):
        db = sqlite3.connect(":memory:")
        items = success.wake_items([build()])
        self.assertEqual(items, success.wake_items([build(now=success.when("2026-12-14T21:00:00+00:00"))]))
        now = NOW.timestamp()
        self.assertEqual(wake.gate(db, "care", items, now)["wake"], "Client Success")
        self.assertIsNone(wake.gate(db, "care", items, now + 60))
        self.assertEqual(len(wake.pending(db)), len(items["items"]))  # handover lost: still listed
        wake.pending(db, items["items"][0]["ref"])
        self.assertEqual(len(wake.pending(db)), len(items["items"]) - 1)
        self.assertIsNone(wake.gate(db, "care", items, now + 120))


class Case9NoOutreachNoCash(unittest.TestCase):
    def test_opt_out_blocks_drafts(self):
        r = build(lambda e: e["groundwork"]["reporting"].update(opted_out=True))
        self.assertIn("client opted out", drafts.monthly_draft(r, "Sam")[1])
        self.assertIn("client opted out", drafts.fortnightly_draft(r, "Sam")[1])
        self.assertNotIn("report_due", types(r))

    def test_unpaid_is_flagged_privately(self):
        r = build(lambda e: e["stripe"].update(status="unpaid"))
        self.assertIn("billing_problem", types(r))
        self.assertNotIn("unpaid", drafts.monthly_draft(r, "Sam")[0].lower())

    def test_trial_is_not_cash_and_money_stays_private(self):
        r = build()
        self.assertIn("Not collected until Stripe shows it", drafts.call_brief(r, "Sam"))
        self.assertNotIn("mrr", json.dumps(r).lower())
        for draft in (drafts.monthly_draft(r, "Sam")[0], drafts.fortnightly_draft(r, "Sam")[0]):
            for word in ("£", "trial", "payment", "churn", "workflow", "supplier", "uncertain", "stripe"):
                self.assertNotIn(word, draft.lower())


class MissedCallSimulation(unittest.TestCase):
    """The intended RC1 behaviour, simulated. 2026-12-14 is a Monday."""

    def sim(self, *rows):
        sent = success.expected_texts([{"at": f"2026-12-{at}:00+00:00", "type": kind} for at, kind in rows])
        return [(at.strftime("%d %H:%M"), kind) for at, kind in sent]

    def test_first_miss_then_reminder_after_four_hours(self):
        self.assertEqual(self.sim(("14T10:00", "miss")), [("14 10:00", "textback"), ("14 14:00", "reminder")])

    def test_second_miss_within_24h_adds_nothing(self):
        self.assertEqual(len(self.sim(("14T10:00", "miss"), ("14T10:05", "miss"), ("15T09:00", "miss"))), 2)

    def test_next_miss_after_24h_texts_again(self):
        sent = self.sim(("14T10:00", "miss"), ("14T10:05", "miss"), ("15T10:01", "miss"))
        self.assertEqual([k for _, k in sent].count("textback"), 2)

    def test_reply_or_conversation_cancels_the_reminder(self):
        for kind in ("reply", "call_completed", "sms_error", "dnd"):
            self.assertEqual(self.sim(("14T10:00", "miss"), ("14T11:00", kind)), [("14 10:00", "textback")], kind)

    def test_reply_overnight_cancels_the_held_reminder(self):
        self.assertEqual(len(self.sim(("14T18:00", "miss"), ("14T23:00", "reply"))), 1)

    def test_evening_miss_reminds_next_morning(self):
        self.assertEqual(self.sim(("14T18:00", "miss"))[1], ("15 09:00", "reminder"))

    def test_saturday_evening_sunday_silent_then_expired(self):
        self.assertEqual(self.sim(("19T18:00", "miss")), [("19 18:00", "textback")])

    def test_opted_out_contact_gets_nothing(self):
        self.assertEqual(self.sim(("14T09:00", "dnd"), ("14T10:00", "miss")), [])


class ObservedCalls(unittest.TestCase):
    def check(self, *events):
        def ev(i, at, kind, direction="inbound", status="completed", duration=None, text="other"):
            return {"id": i, "at": f"2026-12-{at}:00+00:00", "contact": "x", "type": kind, "direction": direction,
                    "status": status, "duration": duration, "kind": text}
        return success.call_handling([ev(*e) for e in events], NOW)

    def test_repeat_inside_cooldown_is_not_silent_but_later_one_is(self):
        out = self.check(("m1", "10T10:00", "call", "inbound", "no-answer"),
                         ("t1", "10T10:00", "sms", "outbound", "delivered", None, "textback"),
                         ("m2", "10T20:00", "call", "inbound", "no-answer"),
                         ("m3", "11T11:00", "call", "inbound", "no-answer"))
        self.assertEqual([s["id"] for s in out["silent"]], ["m3"])

    def test_reminder_after_a_conversation_and_after_hours(self):
        out = self.check(("m1", "10T10:00", "call", "inbound", "no-answer"),
                         ("c1", "10T11:00", "call", "outbound", "completed", 75),
                         ("r1", "10T20:00", "sms", "outbound", "delivered", None, "reminder"))
        self.assertEqual(out["reminder_after_talk"], ["r1"])
        self.assertEqual(out["reminder_out_of_hours"], ["r1"])


class CollectorAndRunner(unittest.TestCase):
    def test_texts_are_reduced_to_a_kind(self):
        kind = collect_evidence.text_kind
        self.assertEqual(kind({"source": "workflow", "body": "Sample: Sorry we missed you"}), "textback")
        self.assertEqual(kind({"source": "workflow", "body": "Still happy to help"}), "reminder")
        self.assertEqual(kind({"body": "I saw that we just missed your call"}), "native_textback")

    def test_review_claims_need_a_real_profile_link(self):
        claims = collect_evidence.review_claims
        page = 'Verified customer via Bark <a href="https://www.bark.com/en/gb/">Bark</a>'
        self.assertEqual(claims(page, [])["unsupported_claims"], ["reviews attributed to Bark"])
        linked = 'Reviews on Rated People <a href="https://www.ratedpeople.com/profile/sample">x</a>'
        self.assertEqual(claims(linked, [])["claims_to_check"], ["reviews attributed to Rated People"])
        self.assertEqual(claims(page, ["Bark"]), {"unsupported_claims": [], "claims_to_check": []})

    def test_wrong_client_evidence_is_refused(self):
        original = client_success.latest
        client_success.latest = lambda *_: (copy.deepcopy(load("evidence.json")), 0)
        try:
            with self.assertRaises(ValueError):
                client_success.record("sample-removals-2", NOW)
        finally:
            client_success.latest = original


if __name__ == "__main__":
    unittest.main()
