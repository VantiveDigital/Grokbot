import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import doodle_pass as d


class Morning(unittest.TestCase):
    def test_priority_review(self):
        from priority_review import weekly_review
        row = dict(slug="test", term="service", samples=49, point_count=49, near=1,
                   unchecked=0, search_hits=0, map_hits=1, completed_at=self.now)
        rows = [dict(row, **change) for change in
                [{}, {"samples": 0}, {"samples": 48}, {"unchecked": 1},
                 {"near": 0, "map_hits": 0}, {"slug":"other"}]]
        result = weekly_review(["test"], lambda sql, params: rows)
        self.assertEqual(list(result), ["test"])
        self.assertEqual([x["next"] for x in result["test"]], [
            "review_service_page_and_matching_projects", "await_baseline",
            "verify_measurement", "verify_measurement", "verify_identity_area_and_service"])

    def test_internal_receipt(self):
        raw = d.checkin(self.now, {"calls": {"items": ["private"]},
            "forms": {"blocked": "secret"}, "care": {"items": [], "gaps": ["name"]},
            "seo": {}, "irrelevant": {"items": []}})
        self.assertEqual(json.loads(raw), {"at": self.now.isoformat(), "checks": {
            "calls": {"status": "checked", "items": 1},
            "forms": {"status": "blocked", "items": 0},
            "care": {"status": "partial", "items": 0},
            "seo": {"status": "blocked", "items": 0}}})

    @patch("doodle_pass.collect", return_value={"calls":{"items":[]}, "forms":{"items":[]}})
    def test_one_receipt_per_saved_pass(self, collect):
        a = d.morning(self.now, self.root)
        self.assertEqual(a.count("GROUNDWORK_CHECK_V1 "), 1)
        self.assertNotIn("GROUNDWORK_CHECK_V1 ", d.morning(self.now, self.root))
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.now = datetime(2026, 12, 15, 6, 30, tzinfo=d.UK)

    @patch("doodle_pass.collect")
    def test_schedule_and_changed_only(self, collect):
        collect.return_value = {"forms":{"items":[]}, "care":{"items":[{"ref":"a"}]}}
        self.assertIn("care 1", d.morning(self.now, self.root))
        self.assertIn("Already", d.morning(self.now, self.root))
        self.assertEqual(collect.call_count, 1)
        self.assertTrue(collect.call_args.args[-1])
        collect.return_value = {"forms":{"items":[]}}
        d.morning(self.now + timedelta(days=1), self.root)
        self.assertFalse(collect.call_args.args[-1])
        self.assertEqual(collect.call_args.args[-2], self.now)
        collect.return_value["care"] = {"items":[{"ref":"a"}]}
        self.assertNotIn("care 1", d.morning(self.now + timedelta(days=7), self.root))
        self.assertTrue(collect.call_args.args[-1])

    @patch("doodle_pass.collect")
    def test_failed_forms_keep_checkpoint(self, collect):
        collect.return_value = {"forms":{"items":[]}}
        d.morning(self.now, self.root)
        collect.return_value = {"forms":{"blocked":"missing"}}
        self.assertIn("incomplete", d.morning(self.now + timedelta(days=1), self.root))
        d.morning(self.now + timedelta(days=2), self.root)
        self.assertEqual(collect.call_args.args[-2], self.now)

    @patch("doodle_pass.run", side_effect=TimeoutError)
    def test_missing_is_not_zero(self, run):
        with patch("doodle_pass.roster", side_effect=KeyError):
            result = d.collect(self.now, self.root, self.now, True)
        self.assertEqual(len(result), 8)
        self.assertTrue(all(row.get("blocked") for row in result.values()))

    def test_onboarding_evidence(self):
        from onboarding_readiness import check_rows
        ready = dict(slug="test", linked=True, captured=True, rank_tracking=True, starts=5,
                     state="ready", stale=False, review_conflict=False, services=32, planned=False)
        self.assertEqual(check_rows([ready])["items"], [])
        gaps = check_rows([dict(ready, starts=2, services=6, review_conflict=True)])["items"]
        self.assertEqual(len(gaps[0]["checks"]), 3)
        self.assertIn("prepare service research", gaps[0]["checks"][-1])

    @patch("doodle_pass.items")
    def test_bad_finance(self, items):
        folder = self.root / "finance" / "snapshots"
        folder.mkdir(parents=True)
        for offset, fake in [(-3, False), (1, False), (0, True)]:
            (folder/"a.json").write_text(json.dumps(dict(schema="x", synthetic=fake,
                default_as_of=(self.now+timedelta(days=offset)).isoformat())))
            with self.assertRaises(ValueError):
                d.finance(self.root, self.now)
        items.assert_not_called()

    def test_active_only(self):
        with patch("pilot_checks.read", return_value=[{"slug":"local-plumber"},{"slug":"other"}]) as read:
            self.assertEqual(d.roster(), ["other"])
            self.assertIn("status='active'", read.call_args.args[0])

    @patch("doodle_pass.run", return_value='{"items": [], "truncated":true}')
    def test_truncated(self, run):
        with self.assertRaises(ValueError):
            d.items("pilot_checks")
