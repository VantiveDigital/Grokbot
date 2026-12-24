#!/usr/bin/env python3
"""SEO bot check (read-only): local SEO first. Map-pack standing from the latest scans, services on
the profile vs ~32, categories, Search Console clicks/queries, keywords tracked.
Usage: venv/bin/python scripts/check_seo.py"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import uk_today  # noqa: E402



def main():
    d = Digest("SEO")
    newest = [latest("gsc_performance", c["slug"])[1] for c in clients.active()]
    if not [x for x in newest if x is not None] or min(x for x in newest if x is not None) > 72:
        run("gsc_performance.py")
    for c in clients.active():
        n, s = c["name"], c["slug"]
        mg, mage = latest("map_grid", s)
        if mg:
            sm = mg.get("summary") or {}
            top3, total = sm.get("top3"), sm.get("points")
            d.note(f"{n}: '{mg.get('keyword')}' top 3 in {top3}/{total} map points ({mage / 24:.0f}d ago)") if len(d.info) < 4 else None
            if top3 is not None and total and top3 / total < 0.2:
                d.need(f"{n}: top 3 in only {top3}/{total} map points for '{mg.get('keyword')}'")
        a, _ = latest("gbp_audit", s)
        if a:
            if a.get("services", 0) < 28:
                d.need(f"{n}: {a['services']} services on the profile (aim ~32, same as the website)")
            if a.get("extra_categories", 0) < 2:
                d.need(f"{n}: only {a.get('extra_categories', 0)} extra categories")
        g, _ = latest("gsc_performance", s)
        if g and g["impressions"] > 50 and g["clicks"] == 0:
            d.need(f"{n}: {g['impressions']:.0f} Search impressions but 0 clicks (avg position {g['position']})")
        if not c.get("keywords"):
            d.need(f"{n}: no target keywords chosen (use local DataForSEO volumes)")
    d.do("Choose services/keywords from locale search data (Research), then one batched site + profile change list to Doodle")
    d.print(12)


if __name__ == "__main__":
    main()
