#!/usr/bin/env python3
"""Google Search Console clicks, impressions and top queries per client site (read-only).

Uses the box Google refresh token (webmasters scope). Compares the last N days (default 28, ending 3
days ago because GSC lags) with the N days before. Sites are matched to clients by domain
(sc-domain:<domain> or a URL-prefix property). Sites in GSC that are not in clients.json are listed.
Usage:
  venv/bin/python scripts/gsc_performance.py [--client slug] [--days 28] [--top 8]
Writes data/gsc_performance/<slug>/<date>.json.
"""
import argparse
import os
import sys
from datetime import timedelta
from urllib.parse import quote, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, google  # noqa: E402
from lib.common import redact, save_json, uk_today  # noqa: E402

API = "https://www.googleapis.com/webmasters/v3"


def domain(u):
    u = (u or "").replace("sc-domain:", "")
    return (urlparse(u).netloc or u).lower().replace("www.", "").strip("/")


def query(site, start, end, dims=None, limit=10):
    body = {"startDate": start, "endDate": end, "rowLimit": limit, **({"dimensions": dims} if dims else {})}
    return google._req("POST", f"{API}/sites/{quote(site, safe='')}/searchAnalytics/query", body=body).get("rows", [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--days", type=int, default=28)
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args()
    sites = google.get(f"{API}/sites").get("siteEntry", [])
    by_dom = {domain(s["siteUrl"]): s["siteUrl"] for s in sites}
    cs = [clients.get(a.client)] if a.client else clients.active()
    end = uk_today() - timedelta(days=3)
    cur = ((end - timedelta(days=a.days - 1)).isoformat(), end.isoformat())
    prev = ((end - timedelta(days=2 * a.days - 1)).isoformat(), (end - timedelta(days=a.days)).isoformat())
    matched = set()
    print(f"Search Console, {cur[0]} to {cur[1]} vs the {a.days} days before")
    for c in cs:
        d = domain(c.get("website") or c.get("gsc_site") or "")
        site = by_dom.get(d)
        if not site:
            print(f"  {c['name']}: not in Search Console{' (' + d + ')' if d else ' (no website)'}")
            continue
        matched.add(d)
        try:
            t, p = (query(site, *cur) or [{}])[0], (query(site, *prev) or [{}])[0]
            qs = query(site, *cur, dims=["query"], limit=a.top)
        except Exception as e:
            print(f"  {c['name']}: ERROR {redact(e)[:100]}")
            continue
        out = {"client": c["slug"], "site": site, "from": cur[0], "to": cur[1],
               "clicks": t.get("clicks", 0), "impressions": t.get("impressions", 0), "ctr": round(t.get("ctr", 0), 4), "position": round(t.get("position", 0), 1),
               "prev": {"clicks": p.get("clicks", 0), "impressions": p.get("impressions", 0), "position": round(p.get("position", 0), 1)},
               "top_queries": [{"query": r["keys"][0], "clicks": r["clicks"], "impressions": r["impressions"], "position": round(r["position"], 1)} for r in qs]}
        save_json("gsc_performance", c["slug"], out)
        tq = ", ".join(f"{q['query']} ({q['clicks']})" for q in out["top_queries"][:3]) or "none"
        print(f"  {c['name']}: {out['clicks']:.0f} clicks (was {out['prev']['clicks']:.0f}), {out['impressions']:.0f} impressions, avg pos {out['position']}; top: {tq}")
    if not a.client:
        extra = [s for dm, s in by_dom.items() if dm not in matched and dm not in ("vantive.digital",)]
        if extra:
            print(f"  in GSC but not matched to a client: {', '.join(extra)}")


if __name__ == "__main__":
    main()
