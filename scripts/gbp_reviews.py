#!/usr/bin/env python3
"""Google reviews: total, rating, new since a date, new 5-star, unreplied, featured quote, review goal.

Source: GBP v4 reviews list (read-only). Port of Groundwork review report + text-summary reviewGoal.
- Headline total/rating = Google's totalReviewCount / averageRating (not a count of imported rows).
- Featured quote: rating >= 4, comment 40-400 chars, preferring reviews since --since, then rating, then newest.
- Review goal (only with --grid map_grid JSON): 3rd-place competitors' votes (rank == 3) with >= 5 reviews,
  median rounded up to 5; if more than 30 away, staged target max(have+10, 25) rounded up to 5.
Usage:
  venv/bin/python scripts/gbp_reviews.py --client daz-roofing [--since YYYY-MM-DD] [--until YYYY-MM-DD]
        [--grid data/map_grid/<slug>/<date>.json] [--no-save]
Default --since: 30 days ago. Writes data/gbp_reviews/<slug>/<date>.json.
"""
import argparse
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, gbp  # noqa: E402
from lib.common import add_days, die, load_json, save_json, uk_today  # noqa: E402

STAGE_GAP, MIN_RIVAL = 30, 5


def median(vals):
    if not vals:
        return None
    s = sorted(vals)
    m = len(s) // 2
    return s[m] if len(s) % 2 else round((s[m - 1] + s[m]) / 2)


def round_up5(n):
    return math.ceil(n / 5) * 5


def review_goal(third, have):
    typical = median([n for n in third if n >= MIN_RIVAL])
    if typical is None:
        return None
    full = max(round_up5(typical), MIN_RIVAL)
    have = have or 0
    if full - have > STAGE_GAP:
        first = round_up5(max(have + 10, 25))
        if first < full:
            return {"thirdPlaceReviews": typical, "target": first, "staged": True}
    return {"thirdPlaceReviews": typical, "target": full, "staged": False}


def third_place_votes(scan):
    return [x["votes"] for cell in scan.get("cells", []) for x in (cell.get("competitors") or [])
            if x.get("rank") == 3 and isinstance(x.get("votes"), int)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True)
    ap.add_argument("--since")
    ap.add_argument("--until", help="exclusive end (default tomorrow)")
    ap.add_argument("--grid")
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    c = clients.get(a.client)
    if not c.get("gbp_location_id"):
        die(f"{c['slug']}: no GBP location id", 0)
    since = a.since or add_days(uk_today().isoformat(), -30)
    until = a.until or add_days(uk_today().isoformat(), 1)
    try:
        raw, total, avg = gbp.list_reviews(c["gbp_account_id"], c["gbp_location_id"])
    except Exception as e:
        die(f"{c['slug']}: reviews API error: {e}")
    reviews = [{"id": r.get("reviewId"), "rating": gbp.STAR.get(r.get("starRating"), 0),
                "author": (r.get("reviewer") or {}).get("displayName"), "body": r.get("comment") or "",
                "posted_at": (r.get("createTime") or "")[:10], "replied": bool(r.get("reviewReply")),
                "replied_at": ((r.get("reviewReply") or {}).get("updateTime") or "")[:10] or None} for r in raw]
    # Strip Google's "(Translated by Google)" tail for quotes.
    for r in reviews:
        r["body"] = r["body"].split("\n\n(Translated by Google)")[0].strip()
    in_win = [r for r in reviews if since <= r["posted_at"] < until]
    unreplied = [r for r in reviews if not r["replied"]]
    pool = [r for r in reviews if r["rating"] >= 4 and 40 <= len(r["body"]) <= 400 and r["posted_at"] < until]
    pool.sort(key=lambda r: (r["posted_at"] >= since, r["rating"], r["posted_at"]), reverse=True)
    featured = pool[0] if pool else None
    rating = round(avg, 1) if avg else (round(sum(r["rating"] for r in reviews) / len(reviews), 1) if reviews else None)
    total = total if total is not None else len(reviews)
    goal, third = None, []
    if a.grid:
        third = third_place_votes(load_json(a.grid))
        goal = review_goal(third, total)
    payload = {"client": c["slug"], "since": since, "until": until, "total": total, "rating": rating,
               "new": len(in_win), "new_five_star": len([r for r in in_win if r["rating"] == 5]),
               "replied_in_window": len([r for r in reviews if r["replied_at"] and since <= r["replied_at"] < until]),
               "unreplied": len(unreplied), "unreplied_list": [{k: r[k] for k in ("author", "rating", "posted_at")} for r in unreplied][:10],
               "featured": featured and {k: featured[k] for k in ("author", "rating", "body", "posted_at")},
               "goal": goal, "third_place_votes": third, "grid_file": a.grid, "imported": len(reviews), "reviews": reviews}
    path = None if a.no_save else save_json("gbp_reviews", c["slug"], payload)
    print(f"{c['name']}: {total} Google reviews, {rating or '-'} average")
    print(f"  since {since}: {payload['new']} new ({payload['new_five_star']} five-star), {payload['replied_in_window']} replies made")
    print(f"  unreplied overall: {payload['unreplied']}")
    if featured:
        print(f"  featured: \"{featured['body'][:90]}{'...' if len(featured['body']) > 90 else ''}\" ({featured['author']}, {featured['rating']}*)")
    if goal:
        print(f"  goal: 3rd place has ~{goal['thirdPlaceReviews']} reviews -> target {goal['target']}{' (first step)' if goal['staged'] else ''}")
    elif a.grid:
        print("  goal: no 3rd-place competitors with 5+ reviews in that scan")
    if path:
        print(f"  saved {path}")


if __name__ == "__main__":
    main()
