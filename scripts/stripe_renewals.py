#!/usr/bin/env python3
"""Who is paying, how much, and the next renewal (Stripe, read-only).

Source: STRIPE_SECRET_KEY if set (GET /v1/subscriptions?status=all, paged with starting_after until
has_more is false; GET /v1/customers paged the same way). Otherwise --from-json with the Stripe
connector's GetSubscriptions output (and optionally --customers-json with GetCustomers).
Renewal = items[0].current_period_end (falls back to the old top-level field). Report day = 5 days
before renewal, Sunday -> Saturday (Nik's rule). Matched to clients.json by stripe_customer_id only.
Usage:
  venv/bin/python scripts/stripe_renewals.py [--from-json subs.json --customers-json customers.json]
Writes data/stripe_renewals/_all/<date>.json.
"""
import argparse
import os
import sys
from datetime import date, datetime, timedelta, timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.common import die, load_json, redact, save_json, uk_today  # noqa: E402

PRIORITY = {"active": 100, "trialing": 90, "past_due": 80, "unpaid": 70, "paused": 60, "incomplete": 50, "canceled": 20, "incomplete_expired": 10}


def stripe_list(path, key):
    out, after = [], None
    for _ in range(50):
        p = {"limit": 100, **({"status": "all"} if path == "subscriptions" else {})}
        if after:
            p["starting_after"] = after
        r = requests.get(f"https://api.stripe.com/v1/{path}", params=p, auth=(key, ""), timeout=30)
        if r.status_code != 200:
            raise RuntimeError(redact(f"Stripe {path}: HTTP {r.status_code}"))
        j = r.json()
        out += j.get("data", [])
        if not j.get("has_more") or not j.get("data"):
            break
        after = j["data"][-1]["id"]
    return out


def ts(t):
    return datetime.fromtimestamp(t, timezone.utc).date().isoformat() if t else None


def report_day(renew):
    d = date.fromisoformat(renew) - timedelta(days=5)
    return (d - timedelta(days=1) if d.weekday() == 6 else d).isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-json")
    ap.add_argument("--customers-json")
    a = ap.parse_args()
    from lib.common import stripe_key
    key = stripe_key()
    if key and not a.from_json:
        subs, custs, source = stripe_list("subscriptions", key), stripe_list("customers", key), "stripe api"
    elif a.from_json:
        j = load_json(a.from_json)
        subs = j.get("data", j if isinstance(j, list) else [])
        if j.get("has_more"):
            print("  WARNING: the JSON says has_more=true; fetch the next page with starting_after")
        custs = load_json(a.customers_json).get("data", []) if a.customers_json else []
        source = f"json {os.path.basename(a.from_json)}"
    else:
        die("no STRIPE_SECRET_KEY on the box; pass --from-json (Stripe connector GetSubscriptions output)", 0)
    names = {c["id"]: c.get("name") for c in custs}
    by_cus = {c["stripe_customer_id"]: c for c in clients.load_all() if c.get("stripe_customer_id")}
    rows = []
    for s in subs:
        it = ((s.get("items") or {}).get("data") or [{}])[0]
        price = it.get("price") or it.get("plan") or {}
        renew = ts(it.get("current_period_end") or s.get("current_period_end"))
        cl = by_cus.get(s["customer"])
        rows.append({"subscription": s["id"], "customer": s["customer"], "customer_name": names.get(s["customer"]),
                     "client": cl["slug"] if cl else None, "client_name": cl["name"] if cl else None, "status": s["status"],
                     "amount_pence": price.get("unit_amount", price.get("amount")), "interval": (price.get("recurring") or {}).get("interval") or price.get("interval"),
                     "current_period_end": renew, "trial_end": ts(s.get("trial_end")), "cancel_at_period_end": s.get("cancel_at_period_end"),
                     "created": ts(s.get("created")), "report_day": report_day(renew) if renew and s["status"] in ("active", "trialing", "past_due", "unpaid") else None})
    # one subscription per customer, chosen like Groundwork chooseSubscription
    best = {}
    for r in rows:
        k = r["customer"]
        if k not in best or (PRIORITY.get(r["status"], 0), r["current_period_end"] or "") > (PRIORITY.get(best[k]["status"], 0), best[k]["current_period_end"] or ""):
            best[k] = r
    live = sorted([r for r in best.values() if r["status"] in ("active", "trialing", "past_due", "unpaid")], key=lambda r: r["current_period_end"] or "")
    today = uk_today().isoformat()
    mrr_paying = sum(r["amount_pence"] or 0 for r in live if r["status"] == "active")
    mrr_trial = sum(r["amount_pence"] or 0 for r in live if r["status"] == "trialing")
    unmatched = [r for r in live if not r["client"]]
    path = save_json("stripe_renewals", "_all", {"source": source, "today": today, "subscriptions": rows, "live": live,
                                                 "mrr_active_pence": mrr_paying, "mrr_trialing_pence": mrr_trial})
    print(f"Stripe ({source}): {len([r for r in live if r['status'] == 'active'])} active £{mrr_paying / 100:,.0f}/mo, "
          f"{len([r for r in live if r['status'] == 'trialing'])} trialing £{mrr_trial / 100:,.0f}/mo, "
          f"{len([r for r in live if r['status'] in ('past_due', 'unpaid')])} past due/unpaid")
    for r in live[:10]:
        who = r["client_name"] or f"{r['customer_name'] or r['customer']} (not in clients.json)"
        print(f"  {r['current_period_end']} {who}: £{(r['amount_pence'] or 0) / 100:.0f} {r['status']}{' CANCELS' if r['cancel_at_period_end'] else ''}; report day {r['report_day']}")
    if unmatched:
        print(f"  {len(unmatched)} live subscription(s) not matched to a client")
    print(f"  saved {path}")


if __name__ == "__main__":
    main()
