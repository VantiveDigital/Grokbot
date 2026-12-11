#!/usr/bin/env python3
"""Who is due a report, and when (Nik's rule, 2026-12-11).

- Full monthly report: 5 days before the next Stripe payment date (current_period_end).
- Fortnightly text update: 14 days after that report date.
- A date on a Sunday moves to the Saturday before.
- First report needs >= 28 days of data since the profile went live (reports_since, else started_on).
- Stale renewal dates are rolled forward a month at a time (anchored on the original day, clamped).
Runs across clients.json (or one --client). No API calls unless --stripe-json is given.

Usage:
  venv/bin/python scripts/report_due.py [--today YYYY-MM-DD] [--days 7] [--client slug]
       [--stripe-json data/stripe_renewals/_all/<date>.json]   # use fresher renewal dates
Writes data/report_due/_all/<date>.json.
"""
import argparse
import calendar
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.common import load_json, save_json, uk_today  # noqa: E402

FIRST_REPORT_AFTER_DAYS = 28
REPORT_BEFORE_DAYS = 5
UPDATE_AFTER_DAYS = 14


def no_sunday(d):
    return d - timedelta(days=1) if d.weekday() == 6 else d


def add_month(d, anchor, n=1):
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(anchor, calendar.monthrange(y, m)[1]))


def schedule(renews, live_since, today, horizon):
    """Return list of events (kind, date) from the last report on or before today through today+horizon."""
    anchor = renews.day
    # roll a stale date forward so the next payment is in the future
    while renews <= today:
        renews = add_month(renews, anchor)
    pays = [add_month(renews, anchor, -1), renews, add_month(renews, anchor, 1)]
    events = []
    for p in pays:
        rep = no_sunday(p - timedelta(days=REPORT_BEFORE_DAYS))
        upd = no_sunday(p - timedelta(days=REPORT_BEFORE_DAYS) + timedelta(days=UPDATE_AFTER_DAYS))
        events += [("monthly_report", rep, p), ("fortnightly_update", upd, p)]
    out = []
    for kind, d, p in sorted(events, key=lambda e: e[1]):
        blocked = None
        if live_since and (d - live_since).days < FIRST_REPORT_AFTER_DAYS and kind == "monthly_report":
            blocked = f"under {FIRST_REPORT_AFTER_DAYS} days of data since {live_since.isoformat()}"
        if live_since and (d - live_since).days < UPDATE_AFTER_DAYS and kind == "fortnightly_update":
            blocked = f"live under {UPDATE_AFTER_DAYS} days"
        out.append({"kind": kind, "date": d.isoformat(), "weekday": d.strftime("%a"), "payment": p.isoformat(), "blocked": blocked})
    return renews, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--today")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--client")
    ap.add_argument("--stripe-json")
    a = ap.parse_args()
    today = date.fromisoformat(a.today) if a.today else uk_today()
    overrides = {}
    if a.stripe_json:
        for s in load_json(a.stripe_json).get("subscriptions", []):
            if s.get("customer") and s.get("current_period_end"):
                overrides[s["customer"]] = s["current_period_end"]
    rows = []
    for c in ([clients.get(a.client)] if a.client else clients.active()):
        renew_s = overrides.get(c.get("stripe_customer_id")) or c.get("current_period_end")
        if not renew_s:
            rows.append({"client": c["slug"], "name": c["name"], "skipped": "no Stripe renewal date"})
            continue
        if c.get("billing_status") in ("canceled", "incomplete_expired"):
            rows.append({"client": c["slug"], "name": c["name"], "skipped": f"billing {c['billing_status']}"})
            continue
        live = c.get("reports_since") or c.get("started_on")
        nxt, ev = schedule(date.fromisoformat(renew_s[:10]), date.fromisoformat(live) if live else None, today, a.days)
        window = [e for e in ev if today.isoformat() <= e["date"] <= (today + timedelta(days=a.days)).isoformat()]
        rows.append({"client": c["slug"], "name": c["name"], "next_payment": nxt.isoformat(), "billing_status": c.get("billing_status"),
                     "live_since": live, "live_since_source": "reports_since" if c.get("reports_since") else "started_on (Stripe)",
                     "report_phone": bool(c.get("report_phone")), "due": window, "schedule": ev})
    path = save_json("report_due", "_all", {"today": today.isoformat(), "horizon_days": a.days, "clients": rows})
    print(f"Reports due {today.isoformat()} to {(today + timedelta(days=a.days)).isoformat()}:")
    n = 0
    items = sorted(((e, r) for r in rows for e in r.get("due", [])), key=lambda x: x[0]["date"])
    for e, r in items:
        if True:
            n += 1
            tag = "TODAY " if e["date"] == today.isoformat() else ""
            what = "monthly report" if e["kind"] == "monthly_report" else "fortnightly text"
            extra = f" [BLOCKED: {e['blocked']}]" if e["blocked"] else ""
            extra += "" if r["report_phone"] else " [no report_phone]"
            if e["date"][5:] in ("12-25", "12-26", "01-01"):
                extra += " [bank holiday: Nik may want it a day earlier]"
            if r.get("billing_status") not in ("active", "trialing"):
                extra += f" [billing {r.get('billing_status')}]"
            print(f"  {tag}{e['weekday']} {e['date']}: {r['name']} {what} (payment {e['payment']}){extra}")
    if not n:
        print("  nothing due")
    sk = [r for r in rows if r.get("skipped")]
    if sk:
        print("  skipped: " + "; ".join(f"{r['client']} ({r['skipped']})" for r in sk))
    print(f"  saved {path}")


if __name__ == "__main__":
    main()
