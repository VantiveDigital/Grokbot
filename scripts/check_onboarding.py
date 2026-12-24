#!/usr/bin/env python3
"""Onboarding bot check (read-only): for clients on trial or onboarding, is everything set up?
Google profile verified, ~32 services, website/phone match (NAP), standard GHL workflows live (MCTB),
onboarding form complete, report phone known, trial end date. Re-runs gbp_audit, ghl_workflows,
nap_check and gbp_services per client when their data is stale.
Usage: venv/bin/python scripts/check_onboarding.py [--all]"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import uk_today, onboarding_url  # noqa: E402
from lib.workflow_profile import inventory
from lib.site_scope import website_handoff


def main():
    d = Digest("Onboarding")
    d.note("Read ONBOARDING.md and RC1.md before setup. RC1 awaits import and delivery QA.")
    everyone = "--all" in sys.argv
    cs = [c for c in clients.active() if everyone or c.get("billing_status") in ("trialing", None, "") or c.get("status") == "onboarding"]
    today = uk_today()
    ob, ob_age = latest("onboarding_read")
    if onboarding_url():
        ob, ob_age, _ = fresh("onboarding_read", max_age_h=24, run_args=[])
    forms = {f["client"]: f for f in (ob or {}).get("forms", []) if f.get("client") and f.get("status") == "submitted"}
    partial = {f["client"]: f for f in (ob or {}).get("forms", []) if f.get("client") and f.get("status") != "submitted"}
    d.note(f"{len(cs)} clients in onboarding/trial: " + ", ".join(c['name'] for c in cs))
    for c in cs:
        s, n = c["slug"], c["name"]
        scope, tasks = website_handoff(c)
        for task in tasks:
            (d.note if scope == "external" else d.need)(f"{n}: {task}")
        end = c.get("trial_end") or c.get("current_period_end")
        if c.get("billing_status") == "trialing" and end:
            left = (date.fromisoformat(end[:10]) - today).days
            if left <= 7:
                d.need(f"{n}: trial ends {end[:10]} ({left} days)")
        if c.get("gbp_location_id"):
            a, age, _ = fresh("gbp_audit", s, 24, ["--client", s])
            if a:
                if a.get("voice_of_merchant") is not True:
                    d.need(f"{n}: Google profile not verified ({a.get('verification_state')})")
                if not isinstance(a.get("services"), int):
                    d.need(f"{n}: verify Google service inventory before sign-off")
                elif a["services"] < 28:
                    d.need(f"{n}: only {a['services']} services on the profile (target ~32, matching the website)")
                if a.get("services") and a.get("described_services") != a["services"]:
                    d.need(f"{n}: verify descriptions on every listed service")
            else:
                d.need(f"{n}: Google audit unavailable. Verify services before sign-off")
            nap, _, _ = fresh("nap_check", s, 72, ["--client", s])
            if nap and nap.get("problems"):
                label = "third-party site, flag only" if scope == "external" else "website vs profile mismatch"
                d.need(f"{n}: {label}: {', '.join(p.replace('_match', '') for p in nap['problems'])}")
        else:
            d.need(f"{n}: no Google profile id on file")
        if c.get("ghl_location_id"):
            w, age, error = fresh("ghl_workflows", s, 24, ["--client", s])
            if error or not w or age is None or age > 24 or not w.get("workflows"):
                d.need(f"{n}: workflow inventory unavailable or stale. Verify in GHL.")
            else:
                result = inventory(w["workflows"], c.get("snapshot_profile") or
                                   ("rc1" if w.get("profile") == "rc1" else "auto"))
                bad = [k + " " + v for k, v in result["standard"].items() if v != "published"]
                bad.extend("unexpected live " + k for k in result["conflicts"])
                if bad:
                    d.need(f"{n}: GHL inventory needs review: {', '.join(bad)}")
        else:
            d.need(f"{n}: verify GHL location before setup")
        if s in partial and s not in forms:
            d.need(f"{n}: onboarding form not finished (missing {'/'.join(partial[s]['missing_sections'][:4])})")
        elif s not in forms:
            d.note(f"{n}: no submitted onboarding form found")
        if not c.get("report_phone"):
            d.need(f"{n}: no report phone on file (reports can't go out)")
    d.age("onboarding forms", ob_age)
    if any("not verified" in x for x in d.attention):
        d.do("Unverified profiles: ask Doodle to get the client to finish Google verification (video/postcard)")
    if any("services on the profile" in x for x in d.attention):
        d.do("Pick services from local search data (Research/SEO) and match the website; profile edits need Doodle's go-ahead")
    if not onboarding_url():
        d.note("Forms are cached. Verify submission using SUPABASE_READONLY_URL before setup.")
    d.print(10)


if __name__ == "__main__":
    main()
