"""Internal candidates only. Doodle verifies current GHL notes, messages and diary before briefing."""
import json
import re
import sys
from datetime import datetime
from pilot_checks import read, UK

SQL = """
with tasks as (
 select contact_id,
 min(due_on) filter(where kind='callback' and coalesce(source_ref,'') not like 'call-me:%%') as callback,
 min(due_on) filter(where kind='other') as promise,
 bool_or(kind='payment') as payment_review,
 max(created_at) filter(where source_ref like 'call-me:%%') as auto_call
 from follow_ups where status='open' and owner='me' group by contact_id
), leads as (
 select contact_id from tasks union select contact_id from lead_sorts where state='engaged'
 union select contact_id from call_requests where created_at>now()-interval '4 days'
 union select contact_id from book_leads where appointment_start>=now()-interval '1 day'
)
select x.contact_id as ref, coalesce(r.first_name,b.first_name,split_part(l.name,' ',1)) as first_name,
 l.state,l.manual_state,l.stage,t.callback,t.promise,t.auto_call,r.created_at as requested,
 b.stopped_reason,
 (select string_agg(s.summary,' ') from (select summary from call_notes where contact_id=x.contact_id
   and called_at>now()-interval '60 days' order by called_at desc limit 8) s) as context,
 l.last_message_at, greatest(l.talked_at,(select max(called_at) from call_notes
 where contact_id=x.contact_id)) as last_call, b.appointment_start as slot,b.stopped_at,
 d.created_at as built,d.texted_at,d.expires_at,t.payment_review,
 exists(select 1 from call_notes n where n.contact_id=x.contact_id
   and n.summary ~* '(taken off (the |our )?list|remove(d)? (me |them |him |her )?from (the |our )?list|do not (call|contact|text)|no further contact|opted out|stop (calling|texting))') as contact_hold
from leads x left join tasks t using(contact_id)
left join lead_sorts l using(contact_id)
left join lateral (select * from call_requests where contact_id=x.contact_id order by created_at desc limit 1) r on true
left join lateral (select * from book_leads where contact_id=x.contact_id order by created_at desc limit 1) b on true
left join lateral (select * from demo_sites where contact_id=x.contact_id order by created_at desc limit 1) d on true
where x.contact_id is not null
and not exists(select from clients where agency_contact_id=x.contact_id or report_contact_id=x.contact_id)
and not exists(select from onboardings where agency_contact_id=x.contact_id and status='submitted')
and not exists(select from meta_events where contact_id=x.contact_id and event='Purchase')
and not exists(select from lead_ratings where contact_id=x.contact_id and rating='poor')
and not exists(select from sms_suppression s where right(regexp_replace(s.phone,'[^0-9]','','g'),10)
 in (select right(regexp_replace(phone,'[^0-9]','','g'),10) from book_leads where contact_id=x.contact_id))
"""

def won_contacts():
    """One bounded read on the agency account. Missing access never means zero wins."""
    from lib.ghl import Ghl, VANTIVE_LOCATION
    api = Ghl(VANTIVE_LOCATION)
    won = set()
    for page in range(1, 11):
        batch = api.get('/opportunities/search', {'location_id': VANTIVE_LOCATION,
                        'status': 'won', 'limit': 100, 'page': page})['opportunities']
        if not isinstance(batch, list):
            raise ValueError('incomplete wins')
        for entry in batch:
            if entry.get('status') != 'won' or not entry.get('contactId'):
                raise ValueError('unverified wins')
            won.add(entry['contactId'])
        if len(batch) < 100:
            return won
    raise ValueError('truncated wins')

def review_focus(row):
    # Hints only. Do not disclose raw summaries or infer consent from them.
    s = (row.get('context') or '').lower()
    if re.search(r"not interested|declined the offer|wrong number|no follow.up|after christmas|next year|asked to wait", s):
        return 'hold', 'Verify refusal or requested timing before considering contact'
    if re.search(r"whats\s?app|payment link|stripe|first payment|trial period", s) or row.get('payment_review'):
        return 'owner', 'Check owner thread, exact terms and signup status'
    if re.search(r"changes? to|amend|revis|remove |promised|send (?:a |the )?(?:site|example|draft|sample)", s):
        return 'work', 'Verify delivery and outstanding edits before another ask'
    if re.search(r"previous provider|burned|let down|failed|bad experience", s):
        return 'review', 'Check whether volume or job quality was the concern'
    if re.search(r"partner|co.owner|discuss with", s):
        return 'review', 'Verify who decides and the agreed callback date'
    if (row.get('stopped_reason') or '').startswith('sales review:'):
        return 'review', 'Booking prompts paused. Check latest owner conversation'
    return 'review', 'Confirm current next step'

def candidate(row, now):
    today = now.astimezone(UK).date()
    if row.get('contact_hold') or {row.get('state'), row.get('manual_state')} & {'lost','dnd','won','customer'}:
        return
    if (row.get('stage') or '').lower() in {'lost','not interested','won'} or row.get('won'):
        return
    slot = row.get('slot')
    call = row.get('last_call')
    due = row.get('callback')
    promise = row.get('promise')
    requested = row.get('requested') or row.get('auto_call')
    if slot and not row.get('stopped_at') and slot.astimezone(UK).date() == today:
        reason = 'Verify booking ' + slot.astimezone(UK).strftime('%H:%M')
        priority = 0
    elif due and due <= today:
        reason, priority = 'Check requested callback ' + due.isoformat(), 1
    elif promise and promise <= today:
        reason, priority = 'Check what we owe before calling', 2
    elif due or promise:
        return
    elif requested and 0 <= (now-requested).total_seconds() <= 4*86400 and (not call or call < requested):
        reason, priority = 'Verify first call still needed', 3
    elif slot and slot > now and not row.get('stopped_at'):
        return
    elif (row.get('manual_state') or row.get('state')) == 'engaged' and any(
            stamp and 0 <= (now-stamp).total_seconds() <= 7*86400 for stamp in (call,row.get('last_message_at'))):
        reason, priority = 'Review active conversation for a reason to call', 4
    else:
        return
    if row.get('payment_review'):
        reason = 'Owner review only / verify terms, Stripe and last contact before any call / ' + reason
    if row.get('built'):
        reason += ' / ' + ('demo expired' if row.get('expires_at') and row['expires_at'] <= now
                           else 'demo text recorded' if row.get('texted_at') else 'demo exists, delivery unknown')
    route, focus = review_focus(row)
    if route == 'hold':
        priority = 6
    return dict(priority=priority, ref=row['ref'], name=row.get('first_name') or 'Unknown',
                route=route, focus=focus, attempted_since_due=bool(due and call and call.astimezone(UK).date() >= due),
                check=reason, last_call=call, last_message=row.get('last_message_at'))

def main():
    now = datetime.now(UK)
    try:
        rows = read(SQL, ())
        try:
            wins = won_contacts()
        except Exception as exc:
            print('Verify GHL wins manually: '+type(exc).__name__, file=sys.stderr)
            wins = None
        items = [c for row in rows if (c := candidate(dict(row, won=row['ref'] in (wins or set())), now))]
        items.sort(key=lambda c: (c['priority'], c['check'], c['ref']))
        print(json.dumps(dict(as_at=now.isoformat(), verify_in_ghl=True,
                              wins_verified=wins is not None, check_stripe_and_whatsapp=True, items=items), default=str))
        return 3 if items else 0
    except Exception as exc:
        print('Morning check incomplete: '+type(exc).__name__, file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
