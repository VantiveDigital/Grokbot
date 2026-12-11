#!/usr/bin/env python3
"""Monthly Google search volumes for service keywords in a town (paid, DataForSEO, small).

Port of Groundwork src/lib/rank/keyword-volume.ts: POST /keywords_data/google_ads/search_volume/live
with location_name "{town},England,United Kingdom", falling back to "United Kingdom" if the town
is rejected. One task (up to 700 keywords) per attempt; at most 2 attempts (town, then UK) and each is
made once. --max-cost is required; balance checked first.

Usage:
  venv/bin/python scripts/keyword_volumes.py --town Accrington --keywords "roofer,roof repair,flat roof" --max-cost 0.20
  venv/bin/python scripts/keyword_volumes.py --client daz-roofing --keywords-file kws.txt --max-cost 0.20
Writes data/keyword_volumes/<slug or town>/<date>.json.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, dfs  # noqa: E402
from lib.common import die, save_json  # noqa: E402

EST_PER_TASK = 0.09  # measured 2026-12-11: one Google Ads search_volume live task = $0.09


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--town")
    ap.add_argument("--keywords")
    ap.add_argument("--keywords-file")
    ap.add_argument("--max-cost", type=float, required=True)
    a = ap.parse_args()
    c = clients.get(a.client) if a.client else None
    town = a.town or (c or {}).get("town")
    kws = []
    if a.keywords:
        kws += a.keywords.split(",")
    if a.keywords_file:
        kws += open(a.keywords_file).read().splitlines()
    seen, clean = set(), []
    for k in kws:
        k = re.sub(r"\s+", " ", k.strip().lower())
        if k and k not in seen and len(k) <= 80:
            seen.add(k)
            clean.append(k)
    clean = clean[:700]
    if not clean:
        die("no keywords given")
    try:
        bal = dfs.preflight(EST_PER_TASK, a.max_cost, min_left=0.5)
    except dfs.DfsError as e:
        die(f"REFUSED: {e}")
    budget = dfs.Budget(a.max_cost)
    attempts = ([(f"{town},England,United Kingdom", town)] if town and town != "UK" else []) + [("United Kingdom", "United Kingdom")]
    result, scope, last_err = None, None, ""
    for loc, sc in attempts:
        try:
            j = dfs.post_once("/keywords_data/google_ads/search_volume/live",
                              [{"keywords": clean, "location_name": loc, "language_code": "en"}], budget, EST_PER_TASK)
            t = j["tasks"][0]
            if t.get("status_code") == 20000:
                result, scope = t.get("result") or [], sc
                break
            last_err = t.get("status_message")
        except dfs.BudgetExceeded as e:
            last_err = str(e)
            break
        except dfs.DfsError as e:
            last_err = str(e)
    if result is None:
        die(f"search volume lookup failed: {last_err} (spent ${budget.spent:.4f})")
    rows = sorted(({"keyword": r.get("keyword"), "search_volume": r.get("search_volume") or 0, "competition": r.get("competition"),
                    "cpc_gbp": r.get("cpc")} for r in result if r.get("keyword")), key=lambda r: -r["search_volume"])
    slug = (c or {}).get("slug") or re.sub(r"\W+", "-", (town or "uk").lower())
    path = save_json("keyword_volumes", slug, {"town": town, "scope": scope, "cost_usd": round(budget.spent, 4), "balance_before": bal, "volumes": rows})
    print(f"Search volumes ({scope}{' - town not accepted, UK fallback' if town and scope != town else ''}), {len(rows)} keywords:")
    for r in rows[:10]:
        print(f"  {r['keyword']}: {r['search_volume']:,}/mo")
    if len(rows) > 10:
        print(f"  ...{len(rows) - 10} more in the JSON")
    print(f"  cost ${budget.spent:.4f} ({budget.calls} call{'s' if budget.calls != 1 else ''}); saved {path}")


if __name__ == "__main__":
    main()
