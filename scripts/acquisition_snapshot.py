#!/usr/bin/env python3
"""Save a private snapshot from Groundwork for acquisition.py. SELECT only. NOT RUN LIVE YET.

  python scripts/acquisition_snapshot.py --from 2026-10-23 --to 2026-12-13 [--out PATH]

This is the only acquisition file that opens a connection, and acquisition.py never imports it.
It needs SUPABASE_READONLY_URL (a role that can only read) and refuses any other connection setting.
Contact references are salted hashes. Names, phone numbers, trades, towns, IP hashes and click ids are
never selected: the click id becomes true or false inside the query.

What Groundwork cannot supply is marked incomplete, not zero: ads per enquiry, bookings, signups and payments.
"""
import argparse
import hashlib
import hmac
import os
import secrets
import sys
from datetime import date, datetime, time, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.acquisition import SCHEMA_VERSION, schemas  # noqa: E402
from lib.common import DATA, redact  # noqa: E402
from lib.local_seo.util import UK, EngineError, atomic_write_json, iso, write_text_atomic  # noqa: E402

HOME = os.path.join(DATA, "acquisition")
QUERIES = {
    "delivery": "select date, ad_id, adset_id, campaign_id, ad_name, spend_pence, impressions, link_clicks, leads, updated_at "
                "from groundwork.meta_insights_daily where date between %s and %s order by date, ad_id",
    "requests": "select id, contact_id, (nullif(trim(fbc), '') is not null) as click_tag, phone_hash, created_at "
                "from groundwork.call_requests where kind = 'call_me' and created_at < %s order by id",
    "ratings": "select contact_id, rating, rated_at from groundwork.lead_ratings order by contact_id",
    "events": "select contact_id, event, sent_at from groundwork.meta_events order by contact_id, event",
}


def private_salt():
    path = os.path.join(HOME, "salt")
    if not os.path.exists(path):
        write_text_atomic(path, secrets.token_hex(32))
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def opaque(salt, prefix, value):
    return prefix + "_" + hmac.new(salt.encode(), str(value).encode(), hashlib.sha256).hexdigest()[:16]


def read(cur, first, last):
    """Run the four fixed queries inside a transaction the server itself confirms is read-only."""
    cur.execute("show transaction_read_only")
    if cur.fetchone()[0] != "on":
        raise EngineError("the connection is not read-only; nothing was read")
    end = datetime.combine(date.fromisoformat(last) + timedelta(days=1), time(), UK)
    args = {"delivery": (first, last), "requests": (end,), "ratings": (), "events": ()}
    out = {}
    for name, sql in QUERIES.items():
        cur.execute(sql, args[name])
        out[name] = cur.fetchall()
    return out, end


def build(rows, first, end, salt, now):
    ref = lambda c: opaque(salt, "c", c)  # noqa: E731
    ads, delivery = {}, []
    for day, ad, adset, campaign, label, spend, impressions, clicks, leads, updated in rows["delivery"]:
        ads[ad] = {"ad": ad, "adset": adset, "campaign": campaign, "label": label}
        delivery.append({"date": day.isoformat(), "ad": ad, "spend_minor": spend, "impressions": impressions, "link_clicks": clicks,
                         "leads_stored": leads, "collected_at": iso(updated)})
    requests = []
    for rid, contact, tagged, phone, created in rows["requests"]:
        r = {"request_id": opaque(salt, "r", rid), "click_tag": bool(tagged), "test": contact == "test",
             "phone_key": opaque(salt, "p", phone), "occurred_at": iso(created), "observed_at": iso(created)}
        if contact:
            r["contact"] = ref(contact)
        requests.append(r)
    stages = [{"stage_id": opaque(salt, "s", f"rating:{c}"), "contact": ref(c), "stage": "fit_good" if rating == "good" else "fit_poor",
               "source": "lead_ratings", "occurred_at": iso(at), "observed_at": iso(at)} for c, rating, at in rows["ratings"]]
    missing = {"complete": False, "reason": "not_in_this_export"}
    return schemas.validate({
        "schema": SCHEMA_VERSION, "currency": "GBP", "timezone": "Europe/London", "scope": "groundwork",
        "window": {"from": first, "to_exclusive": iso(end)}, "default_as_of": iso(now), "collected_at": iso(now),
        "sources": {"delivery": {"complete": True, "expect_every_day": True}, "requests": {"complete": True},
                    # One row per contact: an earlier, different rating has been overwritten.
                    "stages": {"complete": True, "covers": ["fit_good", "fit_poor"], "note": "current rating only, no history"},
                    "subscriptions": missing, "ledger": missing, "studies": missing, "platform_events": {"complete": True}},
        "ads": list(ads.values()), "delivery": delivery, "requests": requests, "stages": stages,
        "platform_events": [{"contact": ref(c), "event": e, "sent_at": iso(at)} for c, e, at in rows["events"]]})


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--from", dest="first", required=True)
    p.add_argument("--to", dest="last", required=True)
    p.add_argument("--out")
    a = p.parse_args(argv)
    url = os.environ.get("SUPABASE_READONLY_URL")
    if not url:
        print("SUPABASE_READONLY_URL is not set. No other connection is used.", file=sys.stderr)
        return 1
    try:
        try:
            import psycopg as pg
        except ImportError:
            import psycopg2 as pg
        conn = pg.connect(url, connect_timeout=15, sslmode="require", options="-c default_transaction_read_only=on -c statement_timeout=20000")
        try:
            cur = conn.cursor()
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            rows, end = read(cur, a.first, a.last)
        finally:
            conn.close()
        now = datetime.now(timezone.utc)
        case = build(rows, a.first, end, private_salt(), now)
        path = a.out or os.path.join(HOME, "snapshots", now.strftime("%Y%m%dT%H%M%SZ") + ".json")
        if os.path.exists(path):
            raise EngineError("that snapshot already exists; refusing to overwrite")
        atomic_write_json(path, case)
    except Exception as exc:
        print(redact(f"{type(exc).__name__}: {exc}" if isinstance(exc, EngineError) else type(exc).__name__)[:200], file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
