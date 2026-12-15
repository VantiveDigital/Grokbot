#!/usr/bin/env python3
"""Ads bot check (read-only): VANTIVE's Facebook Ads pipeline (new and interested leads, quiet ones)
and ad-billing problems seen in Nik's inbox (from the last gmail_triage dry run).
No ad-platform API is connected yet, so spend/CPL are not read.
Usage: venv/bin/python scripts/check_ads.py"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import uk_today  # noqa: E402


def main():
    d = Digest("Ads")
    p, age, _ = fresh("vantive_pipeline", max_age_h=6, run_args=[])
    d.age("pipeline", age)
    fb = [w for w in (p or {}).get("warm", []) if "facebook" in (w.get("pipeline") or "").lower()]
    new = [w for w in fb if (w.get("stage") or "").lower() == "new lead"]
    quiet = [w for w in fb if w in (p or {}).get("stale", []) and (w.get("days_in_stage") or 0) <= 30]
    d.note(f"Facebook Ads pipeline: {len(fb)} warm ({len(new)} new, {len(fb) - len(new)} interested/other)")
    for w in new[:4]:
        d.need(f"New ad lead: {w['name']} ({w['days_in_stage']}d in stage)")
    if quiet:
        d.need(f"{len(quiet)} ad leads went quiet this month: " + ", ".join(w['name'] for w in quiet[:4]))
    g, gage = latest("gmail_triage")
    for i in (g or {}).get("items", []):
        if i["category"] == "urgent" and "facebook" in (i["from"] + i["subject"]).lower() and _recent(i["date"], 30):
            d.need(f"Inbox: {i['subject'][:60]} ({i['date'][:16]})")
    d.age("gmail triage", gage)
    d.note("no Meta/Google Ads API connected: spend, CPL and campaign status not checked")
    if new or quiet:
        d.do("Hand new/quiet ad leads to Sales with context; Nik phones every lead himself")
    d.print()


def _recent(datestr, days):
    from email.utils import parsedate_to_datetime
    try:
        return (date.today() - parsedate_to_datetime(datestr).date()).days <= days
    except Exception:
        return False


if __name__ == "__main__":
    main()
