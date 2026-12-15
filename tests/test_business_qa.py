"""Cross-check commercial decisions against incomplete data."""
import os
import tempfile
import unittest
import test_acquisition as acq
import test_finance as fin
from lib.local_seo.ledger import Ledger, ReservationRefused
from lib.local_seo.compare import latest_pair


class BusinessQA(unittest.TestCase):
    def test_negative_spend_and_fractional_caps_cannot_create_headroom(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Ledger(os.path.join(d, "ledger.db"))
            ledger.set_funding("dfs", 0.0000019, 10)
            for scope in ("client", "run"):
                ledger.set_cap(scope, "id", 1)
            for bad in (0, -1, 0.0000010001, float("nan")):
                with self.assertRaises(ReservationRefused):
                    ledger.reserve("bad", "dfs", "id", "id", bad)
            ledger.reserve("ok", "dfs", "id", "id", 0.000001)
            with self.assertRaises(ReservationRefused):
                ledger.settle("ok", -1)
            self.assertEqual(ledger.summary("dfs")["reserved"]["count"], 1)

    def test_rapid_rescans_and_other_series_do_not_supply_baseline(self):
        scans = [dict(run_id=str(i), series_id=s, completed_at=f"2026-11-{i:02d}T10:00:00Z")
                 for i,s in [(1,"a"),(6,"b"),(13,"a"),(15,"a")]]
        self.assertEqual(latest_pair(scans, {"min_days_between_runs":7}), (scans[0],scans[-1]))

    def test_missing_forecast_holds_and_commitments_reduce_headroom(self):
        def decide(**changes):
            proposal = dict(acq.healthy()["proposal"], **changes)
            return acq.run(acq.healthy(proposal=proposal), acq.APRIL)[0]["decision"]
        for bad in (None, 0, -2):
            d = decide(expected_prospects=bad)
            self.assertEqual(d["decision"], "hold")
            self.assertIsNone(d["ceiling_minor"])
        self.assertEqual(decide(signup_share_range=["0"])["decision"], "hold")
        self.assertEqual(decide(committed_minor=40000)["decision"], "hold")

    def test_partial_invoice_is_not_a_paid_subscription(self):
        inv = dict(invoice="i", subscription="s", customer="c", latest=True, observed_at=fin.SEEN,
                   state="open", paid_minor=100, remaining_minor=19600, service_from="2027-01-01", service_to="2027-02-01")
        r = fin.run(fin.base(contract_items=[fin.item("s", "c")], invoices=[inv]))
        self.assertEqual(r["recurring"]["latest_invoice_paid_minor"], 0)
        self.assertEqual(r["recurring"]["service_covered_minor"], 0)
        self.assertEqual(r["invoices"]["open_minor"], 19600)
        r = fin.run(fin.base(invoices=[dict(inv, currency="usd")]))
        self.assertIsNone(r["invoices"]["open_minor"])
        self.assertIsNone(r["invoices"]["latest_open_minor"])

    def test_unpriced_trials_and_past_due_are_unknown(self):
        r = fin.run(fin.base(contract_items=[fin.item("t","a",None,"trialing"),fin.item("p","b",None,"past_due")]))
        for key in ("trial_minor","past_due_minor","provider_reference_minor"):
            self.assertIsNone(r["recurring"][key])
