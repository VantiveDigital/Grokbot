import os
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from call_brief import brief
from lib.common import redact, stripe_key, onboarding_url
import check_director


class Retention(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 12, 13)
        w = {"now": 0, "before": 9}
        self.row = {"client": "demo", "ghl": {"to": "2026-12-12", "d30": {"calls": w, "leads": w}},
                    "google": {"covered_to": "2026-12-11", "d30": {"calls": w}}}
        self.due = {"today": str(self.day), "clients": [{"client": "demo", "due": []}]}

    def summary(self, age=1):
        return brief("demo", (self.row, age), (self.due, 1), self.day)

    def test_real_zero(self):
        r = self.summary()
        self.assertFalse(r["data_gaps"])
        self.assertEqual(len(r["facts"]), 3)
        self.assertIn("0 vs 9", r["facts"][0])

    def test_stale_or_wrong_client(self):
        self.assertFalse(self.summary(169)["facts"])
        self.row["client"] = "another"
        self.assertFalse(self.summary()["facts"])

    def test_capped(self):
        self.row["ghl"]["limits_hit"] = ["cap"]
        self.row["flags"] = [{"kind": "calls-down", "detail": "false alarm"}]
        r = self.summary()
        self.assertEqual(len(r["facts"]), 1)
        self.assertFalse(r["check_before_call"])
        self.assertTrue(r["data_gaps"])

    def test_broken_source(self):
        self.row["source_errors"] = {"google": "private diagnostic"}
        r = self.summary()
        self.assertNotIn("private diagnostic", str(r))
        self.assertEqual(len(r["facts"]), 2)

    def test_blocked(self):
        self.due["clients"][0]["due"] = [{"kind": "monthly_report", "date": str(self.day), "blocked": "too early"}]
        self.assertIn("too early", self.summary()["check_before_call"][0])

    def test_restricted_first(self):
        with patch.dict(os.environ, STRIPE_RESTRICTED_KEY="dummy-restricted", STRIPE_SECRET_KEY="dummy-other",
                        SUPABASE_READONLY_URL="dummy-readonly", SUPABASE_CONNECTION_STRING="dummy-full"):
            self.assertEqual(stripe_key(), "dummy-restricted")
            self.assertEqual(onboarding_url(), "dummy-readonly")
            self.assertNotIn("dummy", redact(stripe_key()+onboarding_url()))

    def test_failed_refresh(self):
        with patch.object(check_director, "BOTS", [("Care", "check")]), patch.object(
                check_director, "latest", return_value=({"attention": ["stale"]}, 15)), patch.object(
                check_director, "run", return_value=(False, [])), patch.object(
                check_director.Digest, "print", autospec=True) as output, patch.object(sys, "argv", ["director"]):
            check_director.main()
            self.assertIn("check failed", output.call_args.args[0].attention[0])
