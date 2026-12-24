#!/usr/bin/env python3
"""Google & Web bot check (read-only): profile health (gbp_audit), websites up/SSL/speed (site_check),
name/phone/postcode match (nap_check), Search Console clicks (gsc_performance).
Usage: venv/bin/python scripts/check_google_web.py"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import uk_today  # noqa: E402


def main():
    d = Digest("Google & Web")
    ran = {}
    for script, hours, args in (("gbp_audit", 24, []), ("site_check", 24, []), ("nap_check", 72, ["--all"]), ("gsc_performance", 72, [])):
        newest = [latest(script, c["slug"])[1] for c in clients.active()]
        ages = [x for x in newest if x is not None]
        if not ages or min(ages) > hours:
            run(f"{script}.py", *args)
            ran[script] = True
    scores, no_gsc = [], []
    for c in clients.active():
        s, n = c["slug"], c["name"]
        a, aa = latest("gbp_audit", s)
        if a:
            scores.append(f"{n.split()[0]} {a['score']}")
            for x in a.get("checks", []):
                if not x["pass"] and not x["unknown"] and x["check"] in ("verified", "services", "posts", "website", "hours"):
                    d.need(f"{n}: {x['fix'].lower()}")
        sc, _ = latest("site_check", s)
        for p in (sc or {}).get("problems", []):
            if not p.startswith("speed not measured"):
                d.need(f"{n} website: {p}")
        nap, _ = latest("nap_check", s)
        if nap and nap.get("problems"):
            d.need(f"{n}: website vs Google profile mismatch ({', '.join(p.replace('_match', '') for p in nap['problems'])})")
        g, _ = latest("gsc_performance", s)
        if g and g["prev"]["clicks"] >= 20 and g["clicks"] < 0.7 * g["prev"]["clicks"]:
            d.need(f"{n}: Search Console clicks down {g['prev']['clicks']:.0f} -> {g['clicks']:.0f} (28 days)")
        if c.get("website") and not g:
            no_gsc.append(n.split()[0])
    d.note("profile scores: " + ", ".join(scores))
    if no_gsc:
        d.note("not in Search Console: " + ", ".join(no_gsc))
        d.do("Add the missing sites to Search Console (needs Nik/Doodle; the box token can read, a script will not add sites)")
    d.do("Profile/site edits go to Doodle as one batched list per client (GHL version of the site only)")
    d.print(12)


if __name__ == "__main__":
    main()
