"""Measurement plan: what to reuse, what a new run would cost, and why nothing starts.

The plan is unsigned. A missing approved limit, balance or verified price blocks
execution and the plan stays an estimate. No paid task starts because a file is old,
a model suggested it, or a key exists.
"""
import math

from .util import short_id

NATIONS = {"England", "Scotland", "Wales", "Northern Ireland"}


def ceil_cents(usd):
    return math.ceil(round(usd * 100, 6)) / 100


def volume_scopes(main_town, nation):
    """Requested scope first, national fallback second. Both recorded; national never stands in for local."""
    scopes = []
    if main_town and nation in NATIONS:
        scopes.append(f"{main_town},{nation},United Kingdom")
    elif main_town:
        scopes.append(f"{main_town} (nation unknown; resolve before requesting)")
    scopes.append("United Kingdom")
    return scopes


def build(tenant, location_id, as_of_iso, portfolio_terms, grid, series_latest, volumes, main_town, nation, cfg,
          approval=None):
    """series_latest: {term_key: {"age_hours", "reliable"}} for the exact series on this grid."""
    price = cfg.get("price_usd") or {}
    steps, blockers = [], []
    points = grid["eligible_points"] if grid else 0
    for t in portfolio_terms:
        latest = series_latest.get(t["term_key"])
        fresh = latest and latest["age_hours"] <= cfg["freshness_hours"]["scan"] and latest.get("usable", True)
        if fresh:
            steps.append({"op": "reuse_scan", "term_id": t["term_id"], "query": t["exact_text"],
                          "reason": f"latest run {latest['age_hours'] / 24:.0f} days old is still fresh", "cost_usd": 0})
            continue
        if not grid:
            blockers.append("no analysis grid; cannot plan a scan")
            continue
        lookups = points * cfg["worst_path_lookups_per_point"]
        unit = max(price.get("organic_live") or 0, price.get("maps_live") or 0) or None
        steps.append({"op": "scan", "term_id": t["term_id"], "query": t["exact_text"], "grid_id": grid["grid_id"],
                      "points": points, "max_lookups": lookups,
                      "cost_usd": ceil_cents(lookups * unit) if unit else None,
                      "establishes": "pack exposure and pack presence at every eligible point; Maps only where the pack misses",
                      "cannot_establish": "whole-grid Maps share (Maps is skipped where the pack hits)",
                      "reason": "no comparable run" if not latest else f"latest run {latest['age_hours'] / 24:.0f} days old"})
    need_volume = [t for t in portfolio_terms
                   if not (volumes.get(t["term_key"]) or {}).get("scope_actual") or
                   (volumes.get(t["term_key"]) or {}).get("scope_actual") == "United Kingdom"]
    if need_volume:
        scopes = volume_scopes(main_town, nation)
        if "(" in scopes[0]:
            blockers.append("nation unknown; town-level volume scope cannot be resolved")
        unit = price.get("volume_task")
        steps.append({"op": "volumes", "terms": [t["exact_text"] for t in need_volume], "scopes": scopes,
                      "max_tasks": cfg["volume_attempts"], "cost_usd": ceil_cents(unit * cfg["volume_attempts"]) if unit else None,
                      "reason": "local demand unknown", "note": "a national figure informs relative interest only"})
    if any(s.get("cost_usd") is None for s in steps if s["op"] != "reuse_scan"):
        blockers.append("no verified price for a planned operation")
    total = ceil_cents(sum(s.get("cost_usd") or 0 for s in steps))
    if not approval or approval.get("limit_usd") is None:
        blockers.append("no approved spend limit")
    elif total > approval["limit_usd"]:
        blockers.append(f"estimate ${total:.2f} is over the approved ${approval['limit_usd']:.2f}")
    if not approval or approval.get("balance_usd") is None:
        blockers.append("provider balance unknown")
    blockers.append("live collection disabled in this candidate")
    plan = {"tenant": tenant, "location_id": location_id, "as_of": as_of_iso, "steps": steps,
            "estimate_usd": total, "currency": "USD", "price_basis": "repository planning rates, unverified",
            "status": "estimate_only", "blocked_by": sorted(set(blockers)), "signature": None}
    plan["plan_id"] = short_id("plan", {k: v for k, v in plan.items() if k != "as_of"})
    return plan
