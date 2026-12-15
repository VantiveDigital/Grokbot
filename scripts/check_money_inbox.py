#!/usr/bin/env python3
"""Money & Inbox bot check (read-only): Stripe renewals, unpaid/past-due, trials ending, cancellations;
Nik's inbox (gmail_triage DRY RUN: urgent items, what would be archived); DataForSEO balance.
Stripe: live with STRIPE_SECRET_KEY, otherwise the last saved connector export (age shown).
Usage: venv/bin/python scripts/check_money_inbox.py"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import DATA, stripe_key, uk_today  # noqa: E402

CONNECTOR = os.path.join(DATA, "stripe_connector")


def main():
    d = Digest("Money & Inbox")
    today = uk_today()
    if stripe_key():
        s, age, err = fresh("stripe_renewals", max_age_h=12, run_args=[])
        if err or not s or age is None or age > 12:
            d.need("Stripe refresh failed. Verify renewals before reporting revenue.")
            s = None
    elif os.path.isfile(os.path.join(CONNECTOR, "subscriptions.json")):
        s, age = latest("stripe_renewals")
        if s is None or age > 24:
            run("stripe_renewals.py", "--from-json", f"{CONNECTOR}/subscriptions.json", "--customers-json", f"{CONNECTOR}/customers.json")
            s, age = latest("stripe_renewals")
        src_age = (date.today() - date.fromtimestamp(os.path.getmtime(f"{CONNECTOR}/subscriptions.json"))).days
        d.note(f"Stripe from connector export ({src_age}d old); refresh via the Stripe connector or set STRIPE_SECRET_KEY")
    else:
        s = None
        d.need("Stripe data missing. Check restricted access before reporting revenue.")
    if s:
        d.note(f"MRR active £{s['mrr_active_pence'] / 100:,.0f}, trialing £{s['mrr_trialing_pence'] / 100:,.0f}")
        for r in s["live"]:
            who = r["client_name"] or r["customer_name"] or r["customer"]
            days = (date.fromisoformat(r["current_period_end"]) - today).days if r["current_period_end"] else None
            if r["status"] in ("past_due", "unpaid"):
                d.need(f"{who}: {r['status']} (£{(r['amount_pence'] or 0) / 100:.0f})")
            elif r["status"] == "trialing" and days is not None and days <= 7:
                d.need(f"{who}: trial converts {r['current_period_end']} ({days}d), £{(r['amount_pence'] or 0) / 100:.0f}")
            if r.get("cancel_at_period_end"):
                d.need(f"{who}: set to cancel at period end {r['current_period_end']}")
            if not r["client"]:
                d.need(f"{who}: live Stripe subscription not matched to a client in clients.json")
    g, gage, _ = fresh("gmail_triage", max_age_h=6, run_args=["--max", "100"])
    if g:
        week = [i for i in g["items"] if i["category"] == "urgent"]
        recent = [i for i in week if _recent(i["date"], 7)]
        d.note(f"Inbox: {len(g['items'])} emails, {len(week)} urgent ({len(recent)} this week), {len(g['plan']['archive_messages'])} could be archived (dry run)")
        for i in recent[:5]:
            d.need(f"Inbox urgent: {i['subject'][:60]}")
        if g["plan"]["archive_messages"] or g["plan"]["label"]:
            d.do("Inbox tidy is ready: gmail_triage.py --apply labels and archives only (needs Doodle's OK)")
    b, bage, _ = fresh("dfs_balance", max_age_h=24, run_args=[])
    for x in (b or {}).get("alarms", []):
        d.need(f"DataForSEO: {x}")
    if any("unpaid" in x or "past_due" in x for x in d.attention):
        d.do("Unpaid/past-due goes to Doodle for Nik (billing is his call; nothing is charged by scripts)")
    d.print(10)


def _recent(datestr, days):
    from email.utils import parsedate_to_datetime
    try:
        return (date.today() - parsedate_to_datetime(datestr).date()).days <= days
    except Exception:
        return False


if __name__ == "__main__":
    main()
