#!/usr/bin/env python3
"""Geogrid map scan (paid, DataForSEO Live). Exact port of Groundwork runScan.

Per point (default 7x7, 5 km radius, one keyword):
  1. organic/live/advanced (mobile, depth 10): local_pack items, paid dropped.
     Match: place id (if present), phone (last 10 digits, 44->0), website domain, name substring.
     Hit = position 1-3, source "pack".
  2. Only on a pack miss: maps/live/advanced (mobile, depth 20, zoom 13; zoom 12 if empty).
     Paid (maps_paid_item) dropped, reranked from 1. Match place id, phone, name substring.
     Position = max(4, maps rank), source "maps". Not in top 20 = source "not_found".
     Empty even at zoom 12 = "no_results" (grey, not a loss). A thrown point = "error"
     (not a loss; Groundwork wrongly stored these as misses).
Headline: "top 3 at X of N" (cells with position <= 3).

Safety: --max-cost is required. Estimate is checked against it and against the
balance (GET /appendix/user_data) before any paid call. Each paid call is made once
(never retried); a running budget stops the scan at the cap (remaining cells = error).
--estimate-only prints the estimate and spends nothing.

Usage:
  venv/bin/python scripts/map_grid.py --client ad-skip-hire --keyword "skip hire leicester" --max-cost 0.60
     [--size 7] [--radius 5] [--lat 52.63 --lng -1.13] [--estimate-only] [--no-png]
Writes data/map_grid/<slug>/<date>.json and a .png heatmap beside it.
"""
import argparse
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, dfs, grid, heatmap  # noqa: E402
from lib.common import UK, die, norm_phone, redact, save_json, sibling_path, uk_today  # noqa: E402

PACING_S = 0.25
CONCURRENCY = 12
LOOKUP = dfs.USD_PER_LOOKUP_LIVE


def domain_of(url):
    if not url:
        return None
    return url.replace("https://", "").replace("http://", "").removeprefix("www.").split("/")[0].lower() or None


def to_ranked(items):
    kept = [i for i in items if i.get("title") and i.get("type") != "maps_paid_item"]
    ranked = [{"rank": n + 1, "title": i.get("title") or "", "placeId": i.get("place_id"), "domain": i.get("domain"),
               "rating": (i.get("rating") or {}).get("value"), "votes": (i.get("rating") or {}).get("votes_count")}
              for n, i in enumerate(kept)]
    return kept, ranked


def find_target(items, ranked, name, phone, place_id):
    if place_id:
        for r in ranked:
            if r["placeId"] == place_id:
                return r
    p = norm_phone(phone)
    if p:
        for idx, it in enumerate(items):
            if norm_phone(it.get("phone")) == p:
                return ranked[idx]
    needle = name.lower()
    return next((r for r in ranked if needle in r["title"].lower()), None)


def lookup_pack(kw, lat, lng, t, budget):
    j = dfs.post_once("/serp/google/organic/live/advanced", [
        {"keyword": kw, "location_coordinate": f"{lat},{lng}", "language_code": "en", "device": "mobile", "depth": 10}], budget, LOOKUP)
    task = j["tasks"][0]
    if task.get("status_code") != 20000:
        raise dfs.DfsError(f"task {task.get('status_code')}: {task.get('status_message')}")
    items = [i for i in ((task.get("result") or [{}])[0].get("items") or [])
             if i.get("type") == "local_pack" and not i.get("is_paid") and i.get("title")]
    pack = [{"rank": n + 1, "title": i["title"], "placeId": i.get("place_id"), "domain": i.get("domain"),
             "rating": (i.get("rating") or {}).get("value"), "votes": (i.get("rating") or {}).get("votes_count")}
            for n, i in enumerate(items)]
    p, dom, needle = norm_phone(t["phone"]), domain_of(t["website"]), t["name"].lower()
    idx = None
    for n, i in enumerate(items):
        if (t["place_id"] and i.get("place_id") == t["place_id"]) or (p and norm_phone(i.get("phone")) == p) or \
           (dom and (i.get("domain") or "").removeprefix("www.").lower() == dom) or needle in i["title"].lower():
            idx = n
            break
    return {"position": idx + 1 if idx is not None else None, "pack": pack,
            "target": pack[idx] if idx is not None else None, "cost": task.get("cost") or 0}


def lookup_maps(kw, lat, lng, t, budget, zoom=13):
    def ask(z):
        j = dfs.post_once("/serp/google/maps/live/advanced", [
            {"keyword": kw, "location_coordinate": f"{lat},{lng},{z}", "language_code": "en", "device": "mobile", "depth": 20}], budget, LOOKUP)
        task = j["tasks"][0]
        if task.get("status_code") != 20000:
            raise dfs.DfsError(f"task {task.get('status_code')}: {task.get('status_message')}")
        return task
    task = ask(zoom)
    cost = task.get("cost") or 0
    zoom_used = zoom
    if not ((task.get("result") or [{}])[0] or {}).get("items"):
        # Part of runScan's method (open countryside), not an error retry.
        task = ask(zoom - 1)
        cost += task.get("cost") or 0
        zoom_used = zoom - 1
    items = ((task.get("result") or [{}])[0] or {}).get("items") or []
    kept, ranked = to_ranked(items)
    hit = find_target(kept, ranked, t["name"], t["phone"], t["place_id"])
    return {"position": hit["rank"] if hit else None,
            "competitors": [r for r in ranked if r["rank"] < hit["rank"]][:5] if hit else ranked[:5],
            "target": hit, "no_results": len(ranked) == 0, "cost": cost, "zoom": zoom_used}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--render", help="re-draw the heatmap PNG from an existing map_grid JSON (free, no API calls)")
    ap.add_argument("--keyword")
    ap.add_argument("--max-cost", type=float, help="hard USD cap for this scan")
    ap.add_argument("--size", type=int)
    ap.add_argument("--radius", type=float)
    ap.add_argument("--lat", type=float)
    ap.add_argument("--lng", type=float)
    ap.add_argument("--name", help="override match name (default: client name)")
    ap.add_argument("--estimate-only", action="store_true")
    ap.add_argument("--no-png", action="store_true")
    a = ap.parse_args()
    if a.render:
        from lib.common import load_json
        scan = load_json(a.render)
        out, on_map = heatmap.render(scan, sibling_path(a.render, "png"))
        print(f"re-rendered {out} ({'map' if on_map else 'plain'} background). Nothing spent.")
        return
    if not a.client:
        die("--client is required")
    if a.max_cost is None and not a.estimate_only:
        die("--max-cost is required for a paid scan (USD cap)")
    c = clients.get(a.client)
    g = c.get("grid") or {}
    kw = a.keyword or (c.get("keywords") or [None])[0]
    if not kw:
        die(f"{c['slug']}: no keyword (pass --keyword or add keywords in clients.json)")
    lat, lng = a.lat or g.get("lat"), a.lng or g.get("lng")
    if lat is None or lng is None:
        die(f"{c['slug']}: no grid centre (pass --lat/--lng or set grid in clients.json)")
    size, radius = a.size or g.get("size") or 7, a.radius or g.get("radius_km") or 5
    target = {"name": a.name or c["name"], "phone": c.get("gbp_phone"), "website": c.get("website"), "place_id": c.get("google_place_id")}
    points = grid.generate_grid(lat, lng, size, radius)
    n = len(points)
    est_typical = round(n * LOOKUP * 2, 2)          # Groundwork estimateScan: lookups x $0.002 x 2
    est_worst = round(n * LOOKUP * 3, 2)            # + zoom-12 fallback at every point
    if a.estimate_only:
        print(f"{c['name']}: '{kw}' {size}x{size} ({n} points, {radius} km). Estimate up to ${est_typical:.2f}, worst case ${est_worst:.2f}. Nothing spent.")
        return
    try:
        bal = dfs.preflight(est_typical, a.max_cost)
    except dfs.DfsError as e:
        die(f"REFUSED: {e}")

    budget = dfs.Budget(a.max_cost)
    lock = threading.Lock()
    budget_lock_check = budget.check

    def safe_check(x):
        with lock:
            budget_lock_check(x)
    budget.check = safe_check
    orig_add = budget.add

    def safe_add(x):
        with lock:
            orig_add(x)
    budget.add = safe_add

    names, towns_ok = grid.name_towns(points)
    cells = [None] * n
    started = datetime.now(UK)

    stop = threading.Event()

    def work(i):
        pt = points[i]
        if stop.is_set():
            return
        cell = {**pt, "town": names[i], "keyword": kw}
        try:
            pack = lookup_pack(kw, pt["lat"], pt["lng"], target, budget)
            if pack["position"]:
                cell.update(position=pack["position"], raw_maps_position=None, source="pack", found=True, no_results=False,
                            competitors=pack["pack"][:pack["position"] - 1], target=pack["target"], cost=pack["cost"])
            else:
                m = lookup_maps(kw, pt["lat"], pt["lng"], target, budget)
                pos = None if m["position"] is None else max(4, m["position"])
                src = "no_results" if m["no_results"] else ("maps" if pos else "not_found")
                cell.update(position=pos, raw_maps_position=m["position"], source=src, found=pos is not None,
                            no_results=m["no_results"], competitors=m["competitors"], target=m["target"],
                            cost=round(pack["cost"] + m["cost"], 5), maps_zoom=m["zoom"], pack_seen=[x["title"] for x in pack["pack"]])
        except Exception as e:
            cell.update(position=None, raw_maps_position=None, source="error", found=False, no_results=False,
                        competitors=[], target=None, cost=0, error=redact(str(e))[:160])
        cells[i] = cell
        time.sleep(PACING_S)

    import signal

    def _stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _stop)
    interrupted = False
    try:
        with ThreadPoolExecutor(CONCURRENCY) as ex:
            list(ex.map(work, range(n)))
    except KeyboardInterrupt:
        interrupted = True
        stop.set()
    for i in range(n):
        if cells[i] is None:  # never finished: mark as error, not a loss
            cells[i] = {**points[i], "town": names[i], "keyword": kw, "position": None, "raw_maps_position": None,
                        "source": "error", "found": False, "no_results": False, "competitors": [], "target": None,
                        "cost": 0, "error": "interrupted"}

    pos = [x["position"] for x in cells]
    top3 = len([p for p in pos if p is not None and p <= 3])
    found = len([p for p in pos if p is not None])
    by_src = {s: len([x for x in cells if x["source"] == s]) for s in ("pack", "maps", "not_found", "no_results", "error")}
    scanned_at = datetime.now(UK).isoformat(timespec="seconds")
    territory = grid.analyse_territory(cells, kw, scanned_at)
    summary = {"points": n, "top3": top3, "found": found, "best": min([p for p in pos if p is not None], default=None),
               "by_source": by_src, "greenPct": territory["greenPct"] if territory else 0,
               "visibility": grid.visibility_score(pos), "cost_usd": round(budget.spent, 4), "requests": budget.calls}
    payload = {
        "client": c["slug"], "name": c["name"], "keyword": kw, "scanned_on": uk_today().isoformat(),
        "started_at": started.isoformat(timespec="seconds"), "completed_at": scanned_at,
        "grid": {"lat": lat, "lng": lng, "size": size, "radius_km": radius, "generation_key": f"{lat:.5f},{lng:.5f},{size},{radius}"},
        "target": target, "summary": summary, "territory": territory, "towns_named": towns_ok,
        "balance_before_usd": round(bal, 4), "max_cost_usd": a.max_cost,
        "interrupted": interrupted,
        "method": "groundwork runScan port: organic live local_pack, then maps live (floor 4); one attempt per call",
        "cells": cells,
    }
    path = save_json("map_grid", c["slug"], payload)
    png = None
    if not a.no_png:
        try:
            png, on_map = heatmap.render(payload, sibling_path(path, "png"))
        except Exception as e:
            print(f"  heatmap failed: {redact(e)}")
    print(f"{c['name']}: '{kw}' top 3 at {top3} of {n}. Found at {found}, best {summary['best'] or '-'}.")
    print(f"  pack {by_src['pack']}, maps 4+ {by_src['maps']}, not found {by_src['not_found']}, no results {by_src['no_results']}, errors {by_src['error']}")
    if territory:
        win = [t["town"] for t in territory["towns"] if t["state"] == "winning"][:4]
        print(f"  green {territory['greenPct']}% of counted points" + (f"; winning: {', '.join(win)}" if win else ""))
        if territory["rivals"]:
            r0 = territory["rivals"][0]
            print(f"  most-seen top-3 rival: {r0['name']} ({r0['topThreeAt']} pts, {r0['reviews']} reviews)")
    print(f"  cost ${budget.spent:.4f} over {budget.calls} calls (cap ${a.max_cost:.2f}, balance before ${bal:.2f})")
    print(f"  saved {path}")
    if png:
        print(f"  heatmap {png}")


if __name__ == "__main__":
    main()
