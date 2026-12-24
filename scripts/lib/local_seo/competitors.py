"""Rivals across the grid and an honest review milestone (spec section 11).

Counts distinct valid points, never sums review totals across appearances, and keeps
legacy samples labelled: Groundwork stored only the entries ahead of a pack hit (or the
top five Maps entries), so a legacy third place is seen mostly where the client loses.
"""
from .util import norm_text


def _identity(e):
    if e.get("place_id"):
        return "place:" + e["place_id"], True
    if e.get("cid"):
        return "cid:" + str(e["cid"]), True
    return "name:" + norm_text(e.get("title")) + "|" + (e.get("domain") or ""), False


def rivals(observations, labels, target, own_ids, surface="pack"):
    """observations: one run, one series. Returns rivals sorted by distinct points in the top three."""
    table = {}
    valid_points = 0
    for o in observations:
        if o["status"] != "valid":
            continue
        valid_points += 1
        entries = o.get("pack_entries") if surface == "pack" else o.get("maps_entries")
        for e in entries or []:
            key, stable = _identity(e)
            if key in own_ids:
                continue
            r = table.setdefault(key, {"key": key, "name": e.get("title"), "stable_id": stable, "points": set(),
                                       "top3_points": set(), "first_at": set(), "third_at": set(), "reviews": None,
                                       "rating": None, "observed_at": None})
            r["points"].add(o["point_id"])
            if (e.get("rank") or 99) <= 3:
                r["top3_points"].add(o["point_id"])
            if e.get("rank") == 1:
                r["first_at"].add(o["point_id"])
            if e.get("rank") == 3:
                r["third_at"].add(o["point_id"])
            if e.get("reviews") is not None and (r["observed_at"] is None or o["collected_at"] >= r["observed_at"]):
                r["reviews"], r["rating"], r["observed_at"] = e["reviews"], e.get("rating"), o["collected_at"]
    out = []
    for r in table.values():
        towns = {}
        for p in r["first_at"]:
            towns[(labels or {}).get(p) or p] = towns.get((labels or {}).get(p) or p, 0) + 1
        out.append({"name": r["name"], "key": r["key"], "stable_id": r["stable_id"], "points": len(r["points"]),
                    "top3_points": len(r["top3_points"]), "share_top3": round(len(r["top3_points"]) / valid_points, 3)
                    if valid_points else None, "third_place_points": len(r["third_at"]),
                    "leads_in": sorted(towns, key=lambda t: (-towns[t], t))[:4], "reviews": r["reviews"],
                    "rating": r["rating"], "reviews_observed_at": r["observed_at"]})
    out.sort(key=lambda r: (-r["top3_points"], -r["points"], r["key"]))
    return {"valid_points": valid_points, "rivals": out}


def milestone(rival_table, client_reviews, cfg, legacy=False):
    """One attainable review milestone from a frequently seen, comparable third-place rival."""
    if client_reviews is None:
        return {"kind": "none", "reason": "client review total not verified; no milestone"}
    thirds = [r for r in rival_table["rivals"] if r["third_place_points"] and r["reviews"] is not None]
    total_obs = sum(r["third_place_points"] for r in thirds)
    if total_obs < cfg["milestone_min_points"] or not thirds:
        return {"kind": "habit", "reason": f"only {total_obs} third-place observation(s) with a review count",
                "text": "Ask every genuine customer for an honest review after each finished job."}
    best = sorted(thirds, key=lambda r: (-r["third_place_points"], r["key"]))[0]
    values = sorted(r["reviews"] for r in thirds)
    benchmark = best["reviews"]
    out = {"benchmark_rival": best["name"], "benchmark_reviews": benchmark, "seen_third_at": best["third_place_points"],
           "sample_observations": total_obs, "sample_range": [values[0], values[-1]], "client_reviews": client_reviews,
           "legacy_sample": legacy}
    if legacy:
        out["caveat"] = "legacy scans kept only rivals ahead of the client, so this sample leans to places the client loses"
    if client_reviews > benchmark:
        out.update(kind="investigate", reason="client already has more reviews than the comparable third place; "
                   "look at relevance, distance and the profile instead")
        return out
    out.update(kind="milestone", target=benchmark + 1, additional=benchmark + 1 - client_reviews,
               text=f"{benchmark + 1} reviews, {benchmark + 1 - client_reviews} more genuine reviews. "
                    "A helpful target, not a guarantee of a map position.")
    return out
