"""Deduplicate private routine results before waking Grokbot. Local SQLite only, no model or sender."""
import argparse
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path
from lib.common import PRIVATE, UK
from datetime import datetime

ROLES = {'sales':'Sales','forms':'Onboarding','morning':'Doodle',
         'care':'Client Success','ops':'Operations','reply':'Sales'}

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()

def gate(db, mode, data, now):
    """Reply input is a freshly verified latest GHL snapshot from a trusted adapter, never the raw webhook."""
    if data.get('truncated') or data.get('error'):
        raise ValueError('incomplete')
    day = datetime.fromtimestamp(now, UK)
    if mode == 'reply':
        if not all(isinstance(data.get(k),str) and data[k].strip() for k in ('contact','message_id')):
            raise ValueError('identity')
        age = now - data['received_epoch']
        if not 0 <= age <= 300:
            raise ValueError('stale')
        if data.get('latest_inbound') is not True or data.get('eligible') is not True:
            return None
        if age < 25:
            return {'retry_after_seconds':int(25-age)+1}
        if day.weekday()==6 or not 8 <= day.hour < 19:
            return {'defer_to_business_hours':True}
        keys = [digest([mode,data['contact'],data['message_id']])]
    else:
        if not isinstance(data.get('items'),list):
            raise ValueError('items')
        if mode == 'morning' and (day.weekday()>=5 or not data['items']):
            return None
        if mode == 'morning':
            keys = [digest([mode,day.date().isoformat()])]
        else:
            keys = []
            for item in data['items']:
                if not isinstance(item,dict) or not item.get('ref'):
                    raise ValueError('missing reference')
                keys.append(digest([mode,item]))
    db.execute('create table if not exists seen (key text primary key, at integer)')
    db.execute('delete from seen where at < ?', (now-90*86400,))
    changed = [i for i,key in enumerate(keys) if db.execute(
        'insert or ignore into seen values (?,?)',(key,now)).rowcount]
    if mode in ('care','ops'):
        db.execute('create table if not exists pending (key text primary key, ref text, mode text, item text, at integer)')
        for i in changed:
            item = data['items'][i]
            db.execute('delete from pending where mode=? and ref=?', (mode, item['ref']))
            db.execute('insert into pending values (?,?,?,?,?)', (keys[i], item['ref'], mode, json.dumps(item, sort_keys=True), int(now)))
    if changed:
        return dict(wake=ROLES[mode], mode=mode, indexes=changed if mode not in ('morning','reply') else None)
    return None

def pending(db, ref=None):
    """List handed-over issues nobody has acknowledged, or acknowledge one by ref."""
    db.execute('create table if not exists pending (key text primary key, ref text, mode text, item text, at integer)')
    if ref:
        return db.execute('delete from pending where ref=?', (ref,)).rowcount
    return [json.loads(r[0]) for r in db.execute('select item from pending order by at, ref')]

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mode',choices=[*ROLES,'pending','ack'])
    ap.add_argument('--ref', help='issue ref to acknowledge')
    args = ap.parse_args()
    mode = args.mode
    try:
        if mode in ('pending','ack'):
            if mode == 'ack' and not args.ref:
                raise ValueError('ref')
            (Path(PRIVATE)/'state').mkdir(exist_ok=True, mode=0o700)
            db = sqlite3.connect(Path(PRIVATE)/'state'/'wakes.sqlite3',timeout=10)
            try:
                with db:
                    out = pending(db, args.ref if mode == 'ack' else None)
            finally:
                db.close()
            print(json.dumps({'acknowledged': out} if mode == 'ack' else {'items': out}))
            return 3 if mode == 'pending' and out else 0
        data = json.load(sys.stdin)
        directory = Path(PRIVATE)/'state'
        directory.mkdir(exist_ok=True, mode=0o700)
        db = sqlite3.connect(directory/'wakes.sqlite3',timeout=10)
        try:
            with db:
                result = gate(db,mode,data,time.time())
        finally:
            db.close()
        if result:
            print(json.dumps(result))
            return 3 if 'wake' in result else 4
        return 0
    except Exception as exc:
        print('Wake check incomplete: '+type(exc).__name__, file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
