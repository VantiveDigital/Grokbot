"""Series identity and like-for-like comparisons (spec section 10).

Exposure  = confirmed pack hits / eligible valid organic observations (a valid page with
            no pack counts as zero exposure).
Presence  = observations with an actual pack / eligible valid organic observations.
Missing, ambiguous and error points stay out of both denominators. Change uses only the
point ids valid in BOTH runs. Percentages from different grids are never averaged.
"""
from .geometry import adjacency_clusters
from .util import norm_text, short_id

HIT = ("hit", "legacy_hit")
VALID_PACK = ("hit", "absent", "no_pack", "legacy_hit", "legacy_miss")


def series_spec(tenant, location_id, target, query, grid, device="mobile", language="en", country="GB",
                provider="dataforseo", surface="organic_local_pack", depth=10, method_version="pack-v2",
                match_policy="cid|place_id|phone_and_domain"):
    return {"tenant": tenant, "location": location_id,
            "target": {"place_id": target.get("place_id"), "cid": target.get("cid")},
            "query": norm_text(query), "language": language, "country": country, "device": device, "provider": provider,
            "surface": surface, "points": grid["point_hash"], "mask": grid["mask_hash"], "grid": grid["grid_id"],
            "depth": depth, "method_version": method_version, "match_policy": match_policy}


def series_id(spec):
    return short_id("ser", spec, 20)


def metrics(observations, eligible_ids):
    """Standalone coverage for one run."""
    obs = {o["point_id"]: o for o in observations if o["point_id"] in eligible_ids}
    valid = [o for o in obs.values() if o["status"] == "valid" and o["pack_status"] in VALID_PACK]
    hits = sum(1 for o in valid if o["pack_status"] in HIT)
    legacy = any(o["pack_status"].startswith("legacy") for o in valid)
    present = None if legacy else sum(1 for o in valid if o["pack_status"] in ("hit", "absent"))
    missing = sorted(set(eligible_ids) - {o["point_id"] for o in valid})
    reasons = {}
    for pid in missing:
        o = obs.get(pid)
        key = "not observed" if not o else (o.get("pack_null_reason") or o["status"])
        reasons[key] = reasons.get(key, 0) + 1
    n = len(valid)
    return {"expected": len(eligible_ids), "valid": n, "hits": hits, "present": present,
            "exposure": round(hits / n, 4) if n else None,
            "presence": round(present / n, 4) if (n and present is not None) else None,
            "conditional_share": round(hits / present, 4) if present else None,
            "missing": missing, "missing_reasons": reasons, "legacy": legacy}


def _reliability(expected_ids, common, run_flags, cfg):
    reasons = []
    exp = len(expected_ids)
    share = len(common) / exp if exp else 0
    if share < cfg["coverage_min"]:
        reasons.append(f"common coverage {len(common)}/{exp} is under {cfg['coverage_min']:.0%}")
    for flag in run_flags:
        reasons.append(flag)
    missing = sorted(set(expected_ids) - set(common))
    big = [c for c in adjacency_clusters(missing) if len(c) >= cfg["missing_cluster_size"]]
    if big:
        reasons.append(f"{len(big)} cluster(s) of {cfg['missing_cluster_size']}+ adjacent missing points")
    return not reasons, reasons, missing


def compare(baseline, current, eligible_ids, cfg, labels=None):
    """baseline/current: {run_id, completed_at, observations, flags}. Same series only."""
    def valid_ids(run):
        return {o["point_id"] for o in run["observations"]
                if o["point_id"] in eligible_ids and o["status"] == "valid" and o["pack_status"] in VALID_PACK}
    b_by = {o["point_id"]: o for o in baseline["observations"]}
    c_by = {o["point_id"]: o for o in current["observations"]}
    common = sorted(valid_ids(baseline) & valid_ids(current))
    flags = [f for run in (baseline, current) for f in run.get("flags") or []]
    ok, reasons, missing = _reliability(eligible_ids, common, flags, cfg)
    n = len(common)
    bh = sum(1 for p in common if b_by[p]["pack_status"] in HIT)
    ch = sum(1 for p in common if c_by[p]["pack_status"] in HIT)
    out = {"baseline_run": baseline["run_id"], "current_run": current["run_id"],
           "baseline_at": baseline.get("completed_at"), "current_at": current.get("completed_at"),
           "expected_points": len(eligible_ids), "common_valid": n,
           "baseline": {"hits": bh, "of": n, "pct": round(100 * bh / n, 1) if n else None},
           "current": {"hits": ch, "of": n, "pct": round(100 * ch / n, 1) if n else None},
           "change_pp": round(100 * (ch - bh) / n, 1) if n else None,
           "reliable": ok and n > 0, "withheld_reasons": reasons if n else ["empty denominator"],
           "missing_points": missing,
           "missing_areas": sorted({(labels or {}).get(p) or p for p in missing})}
    if not out["reliable"]:
        out["trend"] = None
    else:
        out["trend"] = "up" if ch > bh else "down" if ch < bh else "flat"
    gained = [p for p in common if c_by[p]["pack_status"] in HIT and b_by[p]["pack_status"] not in HIT]
    lost = [p for p in common if b_by[p]["pack_status"] in HIT and c_by[p]["pack_status"] not in HIT]
    out["gained_points"], out["lost_points"] = gained, lost
    return out


def latest_pair(runs, cfg, now_iso=None):
    """Latest completed run and the latest earlier completed run in the same series."""
    from .util import parse_instant
    done = sorted((r for r in runs if r.get("completed_at") and
                   (not now_iso or parse_instant(r["completed_at"]) <= parse_instant(now_iso))),
                  key=lambda r: (parse_instant(r["completed_at"]), r["run_id"]))
    if not done:
        return None, None
    cur = done[-1]
    gap = cfg.get("min_days_between_runs") or 0
    for r in reversed(done[:-1]):
        if r.get("series_id") == cur.get("series_id") and (parse_instant(cur["completed_at"]) - parse_instant(r["completed_at"])).days >= gap:
            return r, cur
    return None, cur
