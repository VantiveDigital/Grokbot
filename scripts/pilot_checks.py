"""On-demand internal checks. No network calls except read-only SQL. No messages or CRM edits."""
import argparse
import json
import os
import re
import sys
from contextlib import closing
from datetime import datetime
from lib.common import UK

SALES = """
select p.id::text as ref, p.created_at, p.expires_at, p.payload->>'message' as draft,
       p.rationale, p.payload->>'contactId' as contact, l.state, l.manual_state,
       l.last_message_at, l.talked_at, t.rating, cf.updated_at as refreshed,
       (select max(called_at) from call_notes where contact_id=l.contact_id) as last_call,
       exists(select 1 from clients where agency_contact_id=l.contact_id)
        or exists(select 1 from meta_events where contact_id=l.contact_id and event='Purchase')
        or exists(select 1 from onboardings where agency_contact_id=l.contact_id
                  and status='submitted') as signed,
       exists(select 1 from book_leads b where b.contact_id=l.contact_id
              and length(regexp_replace(b.phone,'[^0-9]','','g'))>=10) as has_number,
       exists(select 1 from book_leads r join sms_suppression s
              on right(regexp_replace(s.phone,'[^0-9]','','g'),10)
               = right(regexp_replace(r.phone,'[^0-9]','','g'),10)
              where r.contact_id=l.contact_id) as suppressed,
       exists(select 1 from book_leads where contact_id=l.contact_id
              and (stopped_at is null or appointment_start>now())) as booking,
       exists(select 1 from follow_ups where contact_id=l.contact_id and status='open'
              and owner='me' and coalesce(source_ref,'') not like 'call-me:%%') as owner_task,
       count(*) over(partition by p.payload->>'contactId') as copies
from os_proposals p
left join lead_sorts l on l.contact_id=p.payload->>'contactId'
left join lead_ratings t on t.contact_id=l.contact_id
left join call_refreshers cf on cf.contact_id=l.contact_id
where p.status='pending' and p.domain='leads' and p.action in ('ghl.send_sms','leads.reply_send','leads.follow_up_send')
order by p.created_at desc, p.id limit 51
"""
FORMS = """
select o.id::text as ref, o.client_id, o.submitted_at, o.status,
       c.ghl_location_id is not null as linked,
       exists(select 1 from activity_log a where a.client_id=o.client_id
              and a.kind in ('report.sent','profile.services','photos.published')) as service_history,
       c.status as client_status,
       coalesce(o.business_name,'') ilike '%%test%%' as possible_test,
       exists(select 1 from onboardings prior where prior.client_id=o.client_id
              and prior.id<>o.id and prior.status='submitted') as other_submission
from onboardings o left join clients c on c.id=o.client_id
where o.status='submitted' and o.submitted_at>=%s and o.submitted_at<=now()
order by o.submitted_at, o.id limit 51
"""


def sales(row, now):
    """Only propose checks. A clean result never grants authority to send."""
    states = {row.get('state'), row.get('manual_state')}
    draft = row.get('draft') or ''
    why = row.get('rationale') or ''
    created = row['created_at']
    flags = []
    if row.get('suppressed') or states & {'lost', 'dnd'}:
        flags.append('stop_contact')
    if not row.get('has_number'):
        flags.append('verify_suppression_in_ghl')
    if row.get('signed'):
        flags.append('already_client')
    if row.get('rating') == 'poor':
        flags.append('poor_fit')
    if re.search(r"changed (?:their|his|her|my) mind|not interested|declined|opted out|do not contact", why, re.I):
        flags.append('possible_refusal')
    if not row.get('state') or not row.get('contact') or not draft.strip():
        flags.append('missing_context')
    if row.get('expires_at') and row['expires_at'] <= now:
        flags.append('expired')
    if row.get('copies', 1) > 1:
        flags.append('multiple_drafts')
    if row.get('owner_task') or row.get('booking') or 'booked' in states:
        flags.append('check_existing_commitment')
    if any(row.get(k) and row[k] > created for k in ('last_message_at','last_call','talked_at','refreshed')):
        flags.append('new_activity')
    if re.search(r"\b(today|tomorrow|tonight|yesterday|this (morning|evening|afternoon))\b", draft, re.I):
        if created.astimezone(UK).date() != now.astimezone(UK).date():
            flags.append('date_changed')
    if re.search(r"\b(nik|we)(?:'s|’s| are| is|'re|’re)? (free|available|can call)\b", draft, re.I):
        flags.append('confirm_diary')
    if row.get('talked_at') and not row.get('refreshed'):
        flags.append('missing_call_refresher')
    return dict(ref=row['ref'], decision='hold' if flags else 'review_in_ghl', reasons=flags)


def onboarding(row):
    reasons = []
    if row.get('status') != 'submitted' or not row.get('submitted_at'):
        reasons.append('not_submitted')
    if not row.get('client_id') or row.get('client_status') not in {'active','setting_up'}:
        reasons.append('verify_client')
    if row.get('possible_test'):
        reasons.append('possible_test')
    if row.get('other_submission') or row.get('linked') or row.get('service_history'):
        reasons.append('reconcile_existing_setup')
    return dict(ref=row['ref'], decision='hold' if reasons else 'check_stripe_and_ghl',
                reasons=reasons)


def read(sql, params):
    try:
        import psycopg as pg
    except ImportError:
        import psycopg2 as pg
    with closing(pg.connect(os.environ['SUPABASE_READONLY_URL'], connect_timeout=8,
                            sslmode='require')) as db:
        with db.cursor() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            cur.execute("SET LOCAL statement_timeout = '8s'")
            cur.execute('SET LOCAL search_path = pg_catalog, groundwork')
            cur.execute(sql, params)
            columns = [d[0] for d in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mode', choices=['sales','forms'])
    ap.add_argument('--since', type=datetime.fromisoformat, help='inclusive ISO timestamp with UTC offset for forms')
    args = ap.parse_args()
    now = datetime.now(UK)
    if args.mode == 'forms' and (not args.since or not args.since.tzinfo or args.since > now):
        ap.error('forms requires --since with an explicit offset, no later than now')
    try:
        if args.mode == 'sales':
            results = [sales(r, now) for r in read(SALES, ())]
        else:
            results = [onboarding(r) for r in read(FORMS, (args.since,))]
    except Exception as exc:
        print('Check unavailable: '+type(exc).__name__, file=sys.stderr)
        return 1
    print(json.dumps(dict(mode=args.mode, checked_at=now.isoformat(), read_only=True,
                          truncated=len(results)>50, items=results[:50]),indent=2))
    return 1 if len(results)>50 else 3 if results else 0


if __name__ == '__main__':
    sys.exit(main())
