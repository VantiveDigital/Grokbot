"""Synthetic regression cases from the 15 December pilot replay."""
import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

from test_client_success import build, load, client_success, drafts, success


class RetentionQA(unittest.TestCase):
    def test_independent_controls_survive_unknown_billing(self):
        for key, value, reason in (("opted_out", True, "client opted out"),
                                   ("reports_enabled", False, "reports switched off"),
                                   ("recipient_verified", False, "report recipient not verified")):
            for stripe in ({"error": "offline"}, {"collected_at": "2026-12-01T09:00:00Z"}):
                def change(e):
                    e["stripe"].update(stripe)
                    e["groundwork"]["reporting"][key] = value
                r = build(change)
                for fn in (drafts.monthly_draft, drafts.fortnightly_draft):
                    blockers = fn(r, "Sam")[1]
                    self.assertIn(reason, blockers)
                    self.assertIn("no verified renewal date", blockers)

    def test_distinct_age_limits(self):
        for start, days in (("2026-11-19", 27), ("2026-11-18", 28)):
            r = build(lambda e: e["groundwork"]["reporting"].update(live_since=start, reports_since=start))
            self.assertEqual(bool(drafts.monthly_draft(r, "Sam")[1]), days == 27)
            self.assertFalse(drafts.fortnightly_draft(r, "Sam")[1])

    def test_missing_identity_keeps_independent_metrics(self):
        for block, key in (("google", "gbp_location_id"), ("ghl", "location_id"),
                           ("stripe", "subscription_id"), ("groundwork", "client_id")):
            r = build(lambda e: e[block].pop(key))
            self.assertEqual(r["freshness"][block]["status"], "unbound")
            self.assertEqual(r["enquiries"] is None, block == "ghl")
            self.assertEqual(bool(r["reviews"]), block != "google")

    def test_stale_reviews_and_unknown_replies(self):
        r = build(lambda e: e["google"].update(collected_at="2026-11-01T00:00:00Z",
                                                reviews={"total":9876,"unreplied":1}))
        for fn in (drafts.monthly_draft, drafts.fortnightly_draft):
            self.assertNotIn("9876", fn(r,"Sam")[0])
        self.assertFalse(r["reviews"])
        r = build(lambda e: e["google"]["reviews"].pop("unreplied"))
        self.assertNotIn("replied to every", drafts.monthly_draft(r,"Sam")[0])

    def test_late_evidence_and_conflict(self):
        events = [dict(id=str(i), contact="one", direction="inbound", type=kind, at=f"2026-12-12T10:0{i}:00Z")
                  for i,kind in enumerate(("call","call","form","chat"))]
        labels = {"3": dict(category="genuine",reason="asked for quote",confidence="high")}
        a = success.classify(events, labels)
        self.assertEqual(a, success.classify(list(reversed(events)), labels))
        self.assertEqual(a["totals"]["genuine"], 1)
        self.assertEqual(a["totals"]["repeat"], 3)
        self.assertEqual(a["ledger"][0]["evidence_id"], "3")
        labels["1"] = dict(category="outside_scope")
        self.assertEqual(success.classify(events, labels)["totals"]["genuine"], 0)

    def test_lookback_test_contacts_and_channel(self):
        def change(e):
            e["ghl"]["events"] = [dict(id=str(i), contact=c, direction="inbound", type="form", at=day+"T10:00:00Z", test=c=="test")
                                  for i,(c,day) in enumerate([("x","2026-11-14"),("x","2026-11-16"),
                                                             ("y","2026-11-16"),("test","2026-12-01")])]
        r = build(change,labels={k:{"category":"genuine"} for k in ("x","y","test")})
        self.assertEqual(r["enquiries"]["totals"]["raw"],2)
        self.assertEqual(r["enquiries"]["totals"]["genuine"],1)
        text = drafts.monthly_draft(r,"Sam")[0]
        self.assertIn("15 Nov to 14 Dec",text)
        self.assertNotIn("VANTIVE number",text)

    def test_grid_quality(self):
        cells = [dict(row=i//7,col=i%7,position=2) for i in range(49)]
        def measure(points):
            return success.coverage(dict(size=7,terms={"a":points}),"a")
        self.assertIsNone(measure(cells[:44]))
        self.assertEqual(measure(cells[:45])["valid"],45)
        self.assertIsNone(measure(cells[:45]+cells[:1]))
        self.assertIsNone(measure([dict(position=2)]))
        self.assertIsNone(measure(cells[:44]+[dict(cells[44],position=None)]))
        self.assertEqual(measure(cells[:44]+[dict(cells[44],position=None,no_results=True)])["valid"],45)

    def test_best_current_grid_first(self):
        first = dict(now=dict(top3=1,found=40,valid=49),before=dict(found=0))
        best = dict(now=dict(top3=2,found=10,valid=49),before=None)
        self.assertIs(drafts.best_map([first,best]),best)

    def test_one_bad_record_keeps_urgent_handoff(self):
        r = build(lambda e: e["site"].update(broken="offline"))
        buf = io.StringIO()
        with patch.object(client_success, "records", return_value=([r],["bad: ValueError"])), \
                patch("sys.argv", ["client_success.py","care-items"]), redirect_stdout(buf), redirect_stderr(io.StringIO()):
            self.assertEqual(client_success.main(), 1)
        items = json.loads(buf.getvalue())["items"]
        self.assertTrue(any(i["priority"] == "urgent" for i in items))
        self.assertTrue(any(i["ref"] == "bad:build_failed" for i in items))

    def test_empty_draft(self):
        r = build()
        r.update(enquiries=None,work_done=[],reviews={},maps=[])
        for fn in (drafts.monthly_draft,drafts.fortnightly_draft):
            text, blocked = fn(r,"Sam")
            self.assertIsNone(text)
            self.assertTrue(blocked)
