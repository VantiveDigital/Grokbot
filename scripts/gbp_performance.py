#!/usr/bin/env python3
"""Google profile performance for a window vs the same number of days before.

Port of Groundwork fetchDailyMetrics + rangeMetrics (src/lib/gbp/client.ts, metrics.ts).
Calls here are GOOGLE CALL TAPS (CALL_CLICKS on the profile), not calls to the business line.

Usage:
  venv/bin/python scripts/gbp_performance.py --client ad-skip-hire [--from YYYY-MM-DD] [--to YYYY-MM-DD]
        [--days 30] [--history-months 18] [--location locations/123] [--no-save]

Window default: the last --days (30) ending on the last day Google has reported.
Trailing blank days are dropped (Google lags ~3 days; a blank is not a zero).
Directions are zeroed in every period when the profile is CUSTOMER_LOCATION_ONLY.
--history-months N also stores N months of daily rows + calendar-month rollup
(monthly_report.py needs this for "since you started" and the trend).
Read-only. Writes data/gbp_performance/<slug>/<date>.json.
"""
import argparse
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, gbp, google  # noqa: E402
from lib.common import add_days, die, fmt_int, gbp_date, save_json, uk_today  # noqa: E402


def pct(now, before):
    if not before:
        return None
    return round((now - before) / before * 100)


def change(now, before):
    p = pct(now, before)
    return f"(was {fmt_int(before)}{'' if p is None else f', {p:+d}%'})"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--location")
    ap.add_argument("--from", dest="frm")
    ap.add_argument("--to")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--history-months", type=int, default=0)
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()

    c = clients.get(a.client) if a.client else {"slug": "adhoc", "name": a.location, "gbp_location_id": a.location}
    loc = a.location or c.get("gbp_location_id")
    if not loc:
        die(f"{c['slug']}: no GBP location id in clients.json")

    try:
        info = google.get_location(loc, "name,title,serviceArea,metadata")
    except Exception as e:
        die(f"{c['slug']}: cannot read profile: {e}")
    hides = (info.get("serviceArea") or {}).get("businessType") == "CUSTOMER_LOCATION_ONLY"

    today = uk_today()
    back_days = max(a.days * 2 + 10, a.history_months * 31)
    if a.frm:
        back_days = max(back_days, (today - date.fromisoformat(a.frm)).days * 2 + 10)
    start = today - timedelta(days=min(back_days, 540))
    try:
        days = gbp.fetch_daily(loc, start, today)
    except Exception as e:
        die(f"{c['slug']}: performance API error: {e}")
    if not days:
        die(f"{c['slug']}: Google returned no performance data")
    covered_to = days[-1]["date"]

    to = min(a.to or covered_to, covered_to)
    frm = a.frm or add_days(to, -(a.days - 1))
    length = (date.fromisoformat(to) - date.fromisoformat(frm)).days + 1
    prev_to = add_days(frm, -1)
    prev_from = add_days(prev_to, -(length - 1))
    cur = gbp.sum_range(days, frm, to, hides)
    prv = gbp.sum_range(days, prev_from, prev_to, hides)

    payload = {
        "client": c["slug"], "name": info.get("title") or c.get("name"), "location": loc,
        "hides_address": hides, "covered_to": covered_to,
        "window": cur, "previous": prv, "window_days": length,
        "labels": {"calls": "Google call taps (CALL_CLICKS), not calls to the business line"},
        "monthly": gbp.months_from_days(days, hides) if a.history_months else None,
        "daily": days if a.history_months else [d for d in days if d["date"] >= prev_from],
    }
    path = None if a.no_save else save_json("gbp_performance", c["slug"], payload)

    print(f"{payload['name']}: Google profile {gbp_date(frm)} to {gbp_date(to)} ({length} days) vs {gbp_date(prev_from)} to {gbp_date(prev_to)}")
    print(f"  Google call taps {fmt_int(cur['calls'])} {change(cur['calls'], prv['calls'])}")
    print(f"  Website clicks   {fmt_int(cur['websiteClicks'])} {change(cur['websiteClicks'], prv['websiteClicks'])}")
    if hides:
        print("  Directions       0 (address hidden, zeroed in every period)")
    else:
        print(f"  Directions       {fmt_int(cur['directions'])} {change(cur['directions'], prv['directions'])}")
    print(f"  Search views     {fmt_int(cur['searchViews'])} {change(cur['searchViews'], prv['searchViews'])}")
    print(f"  Map views        {fmt_int(cur['mapViews'])} {change(cur['mapViews'], prv['mapViews'])}")
    print(f"  Profile interactions {fmt_int(cur['actions'])} {change(cur['actions'], prv['actions'])}")
    print(f"  Google data through {gbp_date(covered_to)}" + (f"; history {len(payload['monthly'])} months" if a.history_months else ""))
    if path:
        print(f"  saved {path}")


if __name__ == "__main__":
    main()
