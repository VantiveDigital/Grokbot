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
        self.assertEqual(len(result), 7)
        self.assertTrue(all(row.get("blocked") for row in result.values()))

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
