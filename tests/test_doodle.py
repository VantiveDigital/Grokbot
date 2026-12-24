import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from wake import gate
from morning_calls import candidate

NOW = datetime(2026,12,14,9,tzinfo=timezone.utc)
T = NOW.timestamp()

class Doodle(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)

    def test_coalesce_and_dedupe(self):
        e = dict(contact='c',message_id='m',received_epoch=T,latest_inbound=True,eligible=True)
        self.assertIn('retry_after_seconds',gate(self.db,'reply',e,T+10))
        self.assertIsNone(gate(self.db,'reply',dict(e,latest_inbound=False),T+26))
        self.assertEqual(gate(self.db,'reply',e,T+26)['wake'],'Sales')
        self.assertIsNone(gate(self.db,'reply',e,T+28))
        self.assertIsNone(gate(self.db,'reply',dict(e,eligible=None),T+30))
        with self.assertRaises(ValueError):
            gate(self.db,'reply',e,T+360)

    def test_sunday(self):
        e = dict(contact='c',message_id='m',received_epoch=T-86400,latest_inbound=True,eligible=True)
        self.assertIn('defer_to_business_hours',gate(self.db,'reply',e,T-86400+30))

    def test_only_changes(self):
        data = dict(items=[dict(ref='a')])
        self.assertEqual(gate(self.db,'forms',data,T)['wake'],'Onboarding')
        self.assertIsNone(gate(self.db,'forms',data,T+1))
        data['items'].append(dict(ref='b'))
        self.assertEqual(gate(self.db,'forms',data,T+2)['indexes'],[1])
        self.assertEqual(gate(self.db,'morning',data,T)['wake'],'Doodle')
        self.assertIsNone(gate(self.db,'morning',data,T+10))
        with self.assertRaises(ValueError):
            gate(self.db,'forms',dict(data,truncated=True),T)

    def test_call_context(self):
        row = dict(ref='a',requested=NOW,built=NOW)
        self.assertIn('delivery unknown',candidate(row,NOW)['check'])
        self.assertIsNone(candidate(dict(row,state='dnd'),NOW))
        self.assertIsNone(candidate(dict(row,last_call=NOW),NOW))
        self.assertIsNone(candidate(dict(row,callback=NOW.date()+timedelta(days=1)),NOW))
        self.assertEqual(candidate(dict(row,slot=NOW),NOW)['priority'],0)

    def test_sales_holds_and_conflicts(self):
        row = dict(ref='a', state='engaged', callback=NOW.date(), promise=NOW.date(),
                   payment_review=True, last_call=NOW)
        self.assertIsNone(candidate(dict(row, contact_hold=True), NOW))
        self.assertTrue(candidate(row, NOW)['check'].startswith('Owner review only'))
        self.assertIsNone(candidate(dict(row, manual_state='won'), NOW))

    def test_doodle_sales_routes(self):
        row = dict(ref='c', callback=NOW.date(), last_call=NOW)
        self.assertIsNone(candidate(dict(row, won=True), NOW))
        self.assertIsNone(candidate(dict(row, stage='Not Interested'), NOW))
        for phrase, route in [('promised a revised draft','work'), ('After Christmas','hold'),
                              ('Sent WhatsApp update','owner'), ('Speak with partner','review')]:
            result = candidate(dict(row, context=phrase), NOW)
            self.assertEqual(result['route'], route)
            self.assertTrue(result['attempted_since_due'])
            self.assertNotIn(phrase, str(result))

    def test_win_lookup(self):
        from unittest.mock import patch
        from morning_calls import won_contacts
        with patch('lib.ghl.Ghl') as api:
            api.return_value.get.return_value = {'opportunities':[dict(contactId='x',status='won')]}
            self.assertEqual(won_contacts(), {'x'})
            api.return_value.get.return_value = {'opportunities':[dict(contactId='x',status='open')]}
            with self.assertRaises(ValueError):
                won_contacts()
