#!/usr/bin/env python3
"""Client Care bot check (read-only): reports and fortnightly texts due this week, weekly stats
flags (calls down, missed calls not texted back, broken data sources), unreplied reviews.
Runs report_due (12h), client_stats (weekly) and gbp_audit when stale.
Usage: venv/bin/python scripts/check_client_care.py"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import uk_today  # noqa: E402


def main():
    d = Digest("Client Care")
    rd, age, err = fresh("report_due", max_age_h=12, run_args=["--days", "7"])
    d.age("report_due", age)
    if err or not rd or age is None or age > 12:
        d.need("Report calendar unavailable or stale. Refresh before planning calls.")
        rd = None
    for c in (rd or {}).get("clients", []):
        for x in c.get("due", []):
            what = "monthly report" if x["kind"] == "monthly_report" else "fortnightly text"
            warn = [x["blocked"]] if x.get("blocked") else []
            if not c.get("report_phone"):
                warn.append("no report phone")
            if c.get("billing_status") in ("unpaid", "past_due"):
                warn.append(f"billing {c['billing_status']}, check with Doodle first")
            d.need(f"{c['name']}: {what} due {x['weekday']} {x['date']}" + (f" ({'; '.join(warn)})" if warn else ""))
            if x["kind"] == "monthly_report" and not x.get("blocked"):
                d.do(f"Build {c['name']}'s report: venv/bin/python scripts/monthly_report.py --client {c['client']} (draft only; Doodle sends)")
    cs, cage, problem = fresh("client_stats", max_age_h=24 * 7, run_args=[])
    if problem or not cs or cage is None or cage > 168:
        d.need("Weekly stats unavailable or stale. Check sources before calling.")
        cs = None
    d.age("client_stats", cage)
    for c in (cs or {}).get("clients", []):
        if c.get("source_errors") or (c.get("ghl") or {}).get("limits_hit"):
            d.need(f"{c['name']}: incomplete data. Check sources before discussing results.")
        if c.get("flags") or c.get("source_errors"):
            d.do(f"Prepare Nik's call: python scripts/call_brief.py --client {c['client']}")
        for f in c.get("flags", []):
            if (c.get("ghl") or {}).get("limits_hit") and f["kind"] in ("calls-down", "leads-down", "missed-not-texted"):
                continue
            if f["severity"] in ("critical", "watch") and f["kind"] != "source-broken":
                d.need(f"{c['name']}: {f['detail']}")
    if any("texted back" in x for x in d.attention):
        d.do("Missed calls not texted back: MCTB is published in every sub-account, so check the workflow's trigger/conditions in GHL (read-only) and tell Doodle")
    for c in clients.active():
        a, _ = latest("gbp_audit", c["slug"])
        if a and a.get("unreplied_recent"):
            d.need(f"{c['name']}: {a['unreplied_recent']} review(s) without a reply")
    d.print(12)


if __name__ == "__main__":
    main()
