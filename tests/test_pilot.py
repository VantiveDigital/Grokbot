import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pilot_checks import onboarding, sales

NOW = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)


class SalesChecks(unittest.TestCase):
    def run_case(self, **values):
        row = dict(ref="a", contact="private", draft="Shall we change the header?",
                   state="engaged", has_number=True, created_at=NOW-timedelta(hours=1))
        return sales({**row, **values}, NOW)

    def test_review_is_not_authorisation(self):
        self.assertEqual(self.run_case(), dict(ref="a", decision="review_in_ghl", reasons=[]))

    def test_local_day_and_diary(self):
        r = self.run_case(created_at=NOW-timedelta(hours=11), draft="Nik's free today.")
        self.assertEqual(r["reasons"], ["date_changed", "confirm_diary"])

    def test_holds(self):
        for key, val in dict(suppressed=True, has_number=False, state="lost",
                             manual_state="dnd", rating="poor", signed=True,
                             rationale="They changed their mind.", expires_at=NOW,
                             copies=2, last_call=NOW, booking=True, owner_task=True,
                             contact=None, refreshed=NOW, draft="").items():
            with self.subTest(key=key):
                self.assertEqual(self.run_case(**{key: val})["decision"], "hold")

    def test_no_raw_content(self):
        self.assertNotIn("private", str(self.run_case(draft="private", rationale="private")))


class FormChecks(unittest.TestCase):
    def test_only_new_submitted_forms_reach_preflight(self):
        row = dict(ref="a", status="submitted", submitted_at=NOW,
                   client_id="b", client_status="setting_up")
        self.assertEqual(onboarding(row)["decision"], "check_stripe_and_ghl")
        for key, val in dict(client_id=None, status="in_progress", submitted_at=None,
                             linked=True, service_history=True, other_submission=True,
                             possible_test=True, client_status="churned").items():
            with self.subTest(key=key):
                self.assertEqual(onboarding({**row, key: val})["decision"], "hold")
