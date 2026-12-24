"""Run one case end to end, offline and deterministically.

identity -> sources -> catalogue -> grids -> observations -> series metrics and comparisons
-> term register and portfolio -> plan -> competitors -> decisions -> client preview.

Same case + same as-of + same config = byte-identical result (no wall clock inside).
"""
from datetime import date, timedelta

from . import SCHEMA_VERSION, ENGINE_VERSION
from . import actions, adapters, collect, compare, competitors, geometry, identity, planner, terms
from .util import EngineError, iso, london_date, norm_text, parse_instant, sha256_of


# Sources whose absence limits a decision. Missing is a gap, never a zero.
ESSENTIAL = {
    "catalogue": "service fit cannot be judged",
    "onboarding": "main services and capacity are not confirmed by the owner",
    "volumes": "local demand is unknown, so no term can reach the primary weight from demand",
    "search_console": "site search language is unknown",
    "reviews": "the review milestone cannot be set",
    "delivery": "a broken missed-call or enquiry journey would go unseen",
    "enquiry_trends": "outcomes cannot be checked against genuine enquiries",
}


# Gaps that cost nothing to fill: existing read-only scripts or the onboarding record.
FREE_SOURCES = {"onboarding": "confirmed services", "reviews": "review total", "delivery": "delivery checks",
                "search_console": "Search Console queries", "enquiry_trends": "genuine enquiry counts"}


def _target(reg):
    return {"place_id": reg.get("place_id"), "cid": reg.get("cid"), "phone": reg.get("phone"),
            "domain": reg.get("domain"), "name": reg.get("display_name"),
            "shared_phone": reg.get("shared_phone", False), "shared_domain": reg.get("shared_domain", False)}


def _grids(case, report, tenant, location_id):
    out, gaps = {}, []
    if not adapters.usable(report, "grids"):
        return out, ["no analysis grid on record"]
    for g in case["sources"]["grids"].get("grids") or []:
        try:
            if g.get("stored_points"):
                grid = geometry.grid_from_points(tenant, location_id, g["centre_ref"], g["stored_points"], g["size"],
                                                 g["half_width_km"], g.get("centre_rationale", "stored Groundwork grid"))
            else:
                grid = geometry.build_grid(tenant, location_id, g["centre"], g["size"], g["half_width_km"], g.get("mask"),
                                           g.get("labels"))
            grid["grid_key"] = g["grid_key"]
            out[g["grid_key"]] = grid
        except EngineError as e:
            gaps.append(f"grid {g.get('grid_key')}: {e}")
    return out, gaps


def _observations(run, grid, series, target, schema_version, tenant, location_id):
    obs = []
    failed = run.get("failed_points")
    for p in run.get("points") or []:
        if run.get("method") == "legacy":
            o = collect.legacy_point(p.get("position"), p.get("no_results", False),
                                     1 if p.get("error") else failed)
            o["pack_entries"] = [{"rank": c.get("rank"), "title": c.get("title"), "place_id": c.get("placeId"),
                                  "cid": None, "domain": c.get("domain"), "reviews": c.get("votes"),
                                  "rating": c.get("rating")} for c in p.get("competitors") or []]
            o["collected_at"] = run["completed_at"]
        else:
            req = {"keyword": run["query"], "device": run.get("device", "mobile"), "language": run.get("language", "en"),
                   "depth": run.get("depth", 10)}
            o = collect.normalise_point(req, p.get("organic"), p.get("maps"), target, run["completed_at"])
        o.update(schema_version=schema_version, tenant=tenant, location_id=location_id, run_id=run["run_id"],
                 series_id=series, point_id=p["point_id"])
        inc = next((g for g in grid["points"] if g["point_id"] == p["point_id"]), None)
        if inc is None:
            raise EngineError(f"run {run['run_id']} has point {p['point_id']} outside its grid")
        if not inc["included"]:
            o["status"] = "masked"
        obs.append(o)
    return obs


def run_case(case, as_of, cfg, previous=None, approval=None, collisions=None):
    now = parse_instant(as_of)
    if now is None:
        raise EngineError("as-of time is required")
    reg = case.get("registry") or {}
    ident = identity.resolve(case)
    if collisions:  # another tenant claims the same verified id: hold every account involved
        ident["conflicts"] += [f"registry: {c}" for c in collisions]
        ident["held"] = True
    tenant, location_id = ident["tenant"], ident["location_id"]
    result = {"schema_version": SCHEMA_VERSION, "engine_version": ENGINE_VERSION, "tenant": tenant,
              "location_id": location_id, "as_of": iso(now), "as_of_date": london_date(now), "identity": ident,
              "gaps": [], "status": "complete", "degraded": [],
              "input_notes": list((case.get("build") or {}).get("notes") or [])}
    if ident["held"]:
        result["status"] = "held"
        result["gaps"] = ident["conflicts"]
        result["decisions"] = {"primary": None, "alternatives": [], "held": [{"issue_id": f"{tenant}/identity",
                                                                              "reason": "; ".join(ident["conflicts"])}]}
        return result
    report = adapters.source_report(case, now, cfg)
    for name, st in report.items():
        if ident["source_status"].get(name) in ("conflict", "unverified") and st["status"] in ("ok", "stale"):
            st["status"] = "identity_unverified"
    result["sources"] = report
    for name, st in sorted(report.items()):
        if st["status"] not in ("ok", "missing", "ignored"):
            result["gaps"].append(f"{name}: {st['status']}" + (f" ({st.get('reason')})" if st.get("reason") else ""))
            if st["status"] != "stale":
                result["degraded"].append(name)
    # A source the last good run had and this one lost is an outage, not a known gap. Such a run is kept
    # for diagnosis but never becomes the history the next run is compared with.
    result["degraded"] += [n for n in (previous or {}).get("sources_present") or []
                           if report.get(n, {}).get("status") == "missing"]
    for name, blocks in ESSENTIAL.items():
        if report.get(name, {}).get("status") == "missing":
            result["gaps"].append(f"{name}: missing ({blocks})")
    services, contradictions, cat = adapters.services_from(case, report)
    result["catalogue"] = {"services": services, "contradictions": contradictions}
    result["gaps"] += [f"catalogue contradiction: {c}" for c in contradictions]
    if not services:
        result["gaps"].append("no service catalogue; terms cannot be judged for fit")
    zones = list(cat.get("zones") or [])
    sv = SCHEMA_VERSION
    target = _target(reg)

    # Grids and series
    grids, ggaps = _grids(case, report, tenant, location_id)
    result["gaps"] += ggaps
    primary_grid = grids.get(reg.get("primary_grid")) or (next(iter(grids.values())) if grids else None)
    labels = {p["point_id"]: p.get("area_label") for p in primary_grid["points"]} if primary_grid else {}
    runs_by_series, series_meta = {}, {}
    if adapters.usable(report, "scans"):
        for run in case["sources"]["scans"].get("runs") or []:
            if parse_instant(run["completed_at"]) > now:
                result["gaps"].append(f"scan {run['run_id']}: completed after as-of; ignored")
                continue
            grid = grids.get(run["grid_key"])
            if not grid:
                result["gaps"].append(f"scan {run['run_id']}: unknown grid {run['grid_key']}")
                continue
            legacy = run.get("method") == "legacy"
            spec = compare.series_spec(tenant, location_id, target, run["query"], grid, run.get("device", "mobile"),
                                       surface="legacy_combined" if legacy else "organic_local_pack",
                                       depth=run.get("depth", 20 if legacy else 10),
                                       method_version="gw-runscan-legacy-v1" if legacy else collect.METHOD_VERSION,
                                       match_policy="legacy name/phone/domain substring" if legacy else "cid|place_id|phone_and_domain")
            sid = compare.series_id(spec)
            series_meta[sid] = {"series_id": sid, "term_key": norm_text(run["query"]), "query": run["query"],
                                "grid_key": run["grid_key"], "grid_id": grid["grid_id"], "legacy": legacy,
                                "device": spec["device"], "method_version": spec["method_version"]}
            flags = list(run.get("flags") or [])
            if legacy and run.get("failed_points") is None:
                flags.append("legacy scan without lookup counters; misses cannot be told from errors")
            obs = _observations(run, grid, sid, target, sv, tenant, location_id)
            runs_by_series.setdefault(sid, []).append({"run_id": run["run_id"], "completed_at": iso(parse_instant(run["completed_at"])),
                                                       "observations": obs, "flags": flags, "cost_usd": run.get("cost_usd")})
    measurements, scan_stats, series_latest = [], {}, {}
    for sid, runs in sorted(runs_by_series.items()):
        meta = series_meta[sid]
        grid = next(g for g in grids.values() if g["grid_id"] == meta["grid_id"])
        eligible = [p["point_id"] for p in grid["points"] if p["included"]]
        base, cur = compare.latest_pair(runs, cfg, iso(now))
        m = compare.metrics(cur["observations"], eligible)
        row = {**meta, "runs": len(runs), "current_run": cur["run_id"], "current_at": cur["completed_at"],
               "current": {k: v for k, v in m.items() if k != "missing"}, "missing_areas":
               sorted({labels.get(p) or p for p in m["missing"]}) if grid is primary_grid else m["missing"]}
        cmp_labels = {p["point_id"]: p.get("area_label") for p in grid["points"]}
        row["comparison"] = compare.compare(base, cur, eligible, cfg, cmp_labels) if base else None
        row["coverage_ok"] = m["expected"] and m["valid"] / m["expected"] >= cfg["coverage_min"]
        rivals = competitors.rivals(cur["observations"], cmp_labels, target,
                                    {k for k in (f"place:{target['place_id']}" if target["place_id"] else None,
                                                 f"cid:{target['cid']}" if target["cid"] else None) if k})
        row["rivals"] = rivals["rivals"][:8]
        row["rival_sample"] = ("legacy: entries ahead of the client only (biased)" if meta["legacy"]
                               else "complete unpaid pack")
        row["_rivals_full"] = rivals
        # What a map may show: the compared points when there is a fair comparison, else the valid ones.
        shown = (set(eligible) - set(row["comparison"]["missing_points"])
                 if row["comparison"] and row["comparison"]["reliable"] else set(eligible) - set(m["missing"]))
        hit_ids = {o["point_id"] for o in cur["observations"] if o["pack_status"] in compare.HIT}
        row["cells"] = [{"row": p["row"], "col": p["col"], "area": p.get("area_label"),
                         "state": "outside" if not p["included"] else "unknown" if p["point_id"] not in shown
                         else "top3" if p["point_id"] in hit_ids else "not_top3"} for p in grid["points"]]
        row["footprint"] = {"shape": "square", "size": grid["size"], "half_width_km": grid["half_width_km"],
                            "corner_km": grid["corner_km"], "centre": grid["centre_ref"]}
        measurements.append(row)
        prev = scan_stats.get(meta["term_key"])
        if row["coverage_ok"] and (prev is None or (prev.get("legacy") and not meta["legacy"])):
            scan_stats[meta["term_key"]] = {**m, "legacy": meta["legacy"]}
        series_latest[meta["term_key"]] = {"age_hours": round((now - parse_instant(cur["completed_at"])).total_seconds() / 3600, 1),
                                           "usable": bool(row["coverage_ok"]) and not meta["legacy"]}
    if measurements and all(r["legacy"] for r in measurements):
        result["gaps"].append("scans: legacy combined method only; no pack-v2 baseline yet, so pack and Maps cannot be "
                              "separated and client maps stay off")
    result["grids"] = [{k: v for k, v in g.items() if k != "points"} for g in grids.values()]
    result["measurements"] = [{k: v for k, v in r.items() if not k.startswith("_")} for r in measurements]

    # Terms
    brands = [norm_text(b) for b in reg.get("brand_names") or [] if b]
    lang = adapters.customer_language(case, report)
    volumes = adapters.volumes_from(case, report)
    overrides = (cat.get("overrides") or {})
    register = terms.build_register(tenant, services, zones, brands, cat.get("known_places") or [], reg.get("main_town"),
                                    lang, volumes, scan_stats, overrides, cfg)
    portfolio = terms.select(register, services, (previous or {}).get("plan_portfolio"), result["as_of_date"], cfg)
    roles = {}
    if portfolio["anchor"]:
        roles[portfolio["anchor"]["term_id"]] = "anchor"
    for o in portfolio["opportunities"]:
        roles[o["term_id"]] = "exploration" if o.get("exploration") else "opportunity"
    term_records = []
    for row in register:
        role = roles.get(row["term_id"]) or ("excluded" if row["excluded"] else "withheld" if row["withheld"] else
                                             "branded_diagnostic" if row["branded"] else "candidate")
        row["role"] = role
        term_records.append(terms.term_record(tenant, location_id, row, role, sv))
    result["terms"] = {"register": register, "records": term_records}
    review_on = (date.fromisoformat(result["as_of_date"]) + timedelta(days=cfg["review_after_days"])).isoformat()
    result["portfolio"] = {"status": portfolio["status"],
                           "anchor": _brief_term(portfolio["anchor"]),
                           "opportunities": [_brief_term(o) for o in portfolio["opportunities"]],
                           "review_on": review_on, "log": portfolio["log"],
                           "trade_term_baseline": _brief_term(portfolio["trade_term_baseline"]),
                           "differs_from_baseline": portfolio["differs_from_baseline"]}
    if portfolio["status"] != "selected":
        why = "; ".join(portfolio["log"]) or "needs Nik's judgement or more evidence"
        result["gaps"].append(f"portfolio {portfolio['status']}: {why}")

    # Plan
    pterms = [t for t in [portfolio["anchor"], *portfolio["opportunities"]] if t]
    result["plan"] = planner.build(tenant, location_id, iso(now), pterms, primary_grid, series_latest, volumes,
                                   reg.get("main_town"), reg.get("nation"), cfg, approval)

    # Competitors and milestone on the anchor's best series
    anchor_key = portfolio["anchor"]["term_key"] if portfolio["anchor"] else None
    anchor_rows = sorted([r for r in measurements if r["term_key"] == anchor_key],
                         key=lambda r: (r["legacy"], r["current_at"]), reverse=False)
    reviews = case["sources"].get("reviews") if adapters.usable(report, "reviews") else None
    client_reviews = (reviews or {}).get("total")
    ms_row = next((r for r in anchor_rows if not r["legacy"]), anchor_rows[0] if anchor_rows else None)
    if ms_row:
        ms = competitors.milestone(ms_row["_rivals_full"], client_reviews, cfg, legacy=ms_row["legacy"])
        ms["evidence"] = [ms_row["current_run"]]
        ms["term"] = ms_row["query"]
    else:
        ms = {"kind": "none", "reason": "no measured series for the anchor term"}
    result["milestone"] = ms

    # Decisions
    deliv = case["sources"].get("delivery") if adapters.usable(report, "delivery") else {}
    gaps_for_actions = []
    for r in measurements:
        if r["term_key"] in {t["term_key"] for t in pterms} and not r["coverage_ok"]:
            gaps_for_actions.append({"summary": f"'{r['query']}' run {r['current_run']} has {r['current']['valid']}/"
                                                f"{r['current']['expected']} valid points", "ref": r["current_run"]})
    weak = []
    for r in measurements:
        t = next((t for t in pterms if t["term_key"] == r["term_key"]), None)
        if t and r["coverage_ok"] and not r["legacy"] and (r["current"]["exposure"] or 0) < 0.2 and \
                (r["current"]["presence"] or 0) >= 0.5:
            svc = next((s for s in services if s["service_id"] == t["service_id"]), {})
            weak.append({"service_id": t["service_id"], "service_name": svc.get("name", t["service_id"]),
                         "term": r["query"], "evidence": [r["current_run"]]})
    outer = None
    if primary_grid and anchor_rows:
        best = anchor_rows[-1]
        if best["coverage_ok"] and best["current"]["exposure"] and best["current"]["exposure"] >= 0.3:
            grid_pts = {p["point_id"]: p for p in primary_grid["points"]}
            runobs = next(run for run in runs_by_series[best["series_id"]] if run["run_id"] == best["current_run"])["observations"]
            inner = [o for o in runobs if o["status"] == "valid" and grid_pts[o["point_id"]]["distance_km"] <= primary_grid["half_width_km"] / 2]
            outer_o = [o for o in runobs if o["status"] == "valid" and grid_pts[o["point_id"]]["distance_km"] > primary_grid["half_width_km"]]
            hit = lambda xs: sum(1 for o in xs if o["pack_status"] in compare.HIT) / len(xs) if xs else 0
            if inner and outer_o and hit(inner) >= 0.6 and hit(outer_o) <= 0.2:
                outer = {"service_id": portfolio["anchor"]["service_id"], "evidence": [best["current_run"]],
                         "areas": sorted({labels.get(o["point_id"]) or o["point_id"] for o in outer_o
                                          if o["pack_status"] not in compare.HIT})}
    ms_for_actions = dict(ms)
    ctx = {"tenant": tenant, "location_id": location_id, "schema_version": sv, "as_of_date": result["as_of_date"],
           "delivery_faults": (deliv or {}).get("faults") or [],
           "profile": {"verified": (deliv or {}).get("profile_verified"), "ref": "delivery.profile_verified"},
           "measurement_gaps": gaps_for_actions, "enquiries": (case["sources"].get("enquiry_trends") or {})
           if adapters.usable(report, "enquiry_trends") else {},
           "free_gaps": [label for name, label in FREE_SOURCES.items() if report.get(name, {}).get("status") == "missing"],
           "weak_services": weak, "outer_districts": outer, "milestone": ms_for_actions,
           "open_actions": (case["sources"].get("open_actions") or {}).get("items") if adapters.usable(report, "open_actions") else [],
           "experiments": (case["sources"].get("experiments") or {}).get("items") if adapters.usable(report, "experiments") else []}
    result["decisions"] = actions.choose(ctx, cfg)
    if result["gaps"] and result["status"] == "complete":
        result["status"] = "partial"
    result["fingerprint"] = sha256_of({k: result[k] for k in ("portfolio", "decisions", "milestone", "gaps")})
    return result


def _brief_term(row):
    if not row:
        return None
    return {"term_id": row["term_id"], "text": row["exact_text"], "term_key": row["term_key"], "service_id": row["service_id"],
            "geo_scope": row["geo_scope"], "score": row["score"], "band": row["band"], "known_weight": row["known_weight"],
            "ratings": row["ratings"], "reasons": row["rating_reasons"], "primary_eligible": row["primary_eligible"]}
