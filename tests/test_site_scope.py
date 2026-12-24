import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from lib.site_scope import website_handoff


class WebsiteScope(unittest.TestCase):
    def test_external_site_is_audit_only(self):
        for record in [{"slug": "cynthia"}, {"website_owner": "external"}]:
            state, notes = website_handoff(record)
            self.assertEqual(state, "external")
            self.assertIn("audit only", notes[0])

    def test_url_does_not_authorise_edits(self):
        self.assertEqual(website_handoff({"website_url": "example.org"})[0], "unknown")

    def test_managed_site_requires_success_and_failure_evidence(self):
        qa = dict(url="example.org", location="a", mobile_cta=True, desktop_cta=True, form_delivery=True)
        record = dict(website_owner="vantive", website_url="example.org", ghl_location_id="a", website_qa=qa)
        self.assertEqual(len(website_handoff(record)[1]), 1)
        qa["form_failure"] = True
        self.assertEqual(website_handoff(record)[1], [])
        for field in ["website_url", "ghl_location_id"]:
            self.assertTrue(website_handoff(dict(record, **{field: "different"}))[1])
