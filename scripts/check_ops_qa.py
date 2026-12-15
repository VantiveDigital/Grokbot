#!/usr/bin/env python3
"""Ops & QA bot check (read-only): are the tools healthy? Env keys present (names only), data
freshness per script, broken data sources (Google 403s, missing tokens), GHL standard workflows,
website problems, clients.json blanks, DataForSEO balance and spend.
Usage: venv/bin/python scripts/check_ops_qa.py"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import onboarding_url, stripe_key, uk_today  # noqa: E402

ENV = ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GBP_REFRESH_TOKEN", "DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD", "GHL_VANTIVE_PIT",
       "PAGESPEED_API_KEY"]
FRESH = {"client_stats": 24 * 8, "report_due": 48, "gbp_audit": 72, "site_check": 72, "ghl_workflows": 72, "dfs_balance": 48, "vantive_pipeline": 48}
KEY_FIELDS = ["gbp_location_id", "ghl_location_id", "website", "report_phone", "first_name", "stripe_customer_id", "town"]


def main():
    d = Digest("Ops & QA")
    missing = [e for e in ENV if not os.environ.get(e)]
    if not stripe_key():
        missing.append("STRIPE_RESTRICTED_KEY")
    if not onboarding_url():
        missing.append("SUPABASE_READONLY_URL")
    d.note("env keys missing: " + (", ".join(missing) or "none"))
    for c in clients.active():
        if c.get("ghl_location_id") and not os.environ.get(c.get("ghl_token_env") or f"GHL_TOKEN_{c['ghl_location_id']}"):
            d.need(f"{c['name']}: GHL token env var not set")
    for script, hours in FRESH.items():
        ages = [x for x in [latest(script, "_all")[1]] + [latest(script, c["slug"])[1] for c in clients.active()] if x is not None]
        if not ages:
            d.need(f"{script}: never run")
        elif min(ages) > hours:
            d.need(f"{script}: last run {min(ages) / 24:.1f} days ago")
    for cl in clients.active():
        c = latest("client_stats", cl["slug"])[0] or {}
        for k, v in (c.get("source_errors") or {}).items():
            d.need(f"{c['name']}: {k} data failing ({v[:60]})")
    for c in clients.active():
        w, _ = latest("ghl_workflows", c["slug"])
        if w and w["standard"].get("missed call text back") != "published":
            d.need(f"{c['name']}: missed-call text-back not published")
        sc, _ = latest("site_check", c["slug"])
        if sc and "site down" in sc.get("problems", []):
            d.need(f"{c['name']}: website down")
        blanks = [f for f in KEY_FIELDS if not c.get(f)]
        if blanks:
            d.note(f"{c['name']}: blank in clients.json: {', '.join(blanks)}") if len(d.info) < 4 else None
    b, _, _ = fresh("dfs_balance", max_age_h=12, run_args=[])
    if b:
        d.note(f"DataForSEO ${b['balance']:.2f}" + (f", ${b['spent_since_previous']:.2f} spent since last check" if b.get("spent_since_previous") else ""))
        for x in b.get("alarms", []):
            d.need(f"DataForSEO: {x}")
    if any("403" in x for x in d.attention):
        d.do("Google 403 = profile not verified or access lost; check gbp_audit verification_state")
    d.print(12)


if __name__ == "__main__":
    main()
