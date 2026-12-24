import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from lib.workflow_profile import CORE, HELPERS, RETIRED, inventory


def rows(names, status='published'):
    return [dict(name='Vantive - ' + n, status=status) for n in names]


class WorkflowChecks(unittest.TestCase):
    def test_clean(self):
        result = inventory(rows(CORE.values()) + rows(HELPERS.values()) + rows(RETIRED, 'draft'))
        self.assertEqual(result['profile'], 'rc1')
        self.assertEqual(list(result['standard'].values()), ['published'] * 6)
        self.assertEqual(result['conflicts'], [])

    def test_missing_helpers(self):
        self.assertEqual(inventory(rows(CORE.values()))['profile'], 'basic')
        self.assertEqual(inventory(rows(CORE.values()), 'rc1')['standard']['cooldown'], 'missing')
        self.assertEqual(inventory(rows([HELPERS['cooldown']]))['standard']['cancel reminder'], 'missing')

    def test_archive_and_collision(self):
        result = inventory(rows(['archive - missed call text back - backup', 'contact form']), 'rc1')
        self.assertEqual(result['standard']['missed call text back'], 'missing')
        self.assertEqual(len(result['conflicts']), 2)
        self.assertEqual(inventory(rows(CORE.values()) * 2)['standard']['contact form'], 'duplicate')

    def test_legacy_form(self):
        self.assertEqual(inventory(rows(['contact form']))['standard']['contact form'], 'published')
        self.assertEqual(inventory(rows(RETIRED), 'rc1')['conflicts'], sorted(RETIRED))
