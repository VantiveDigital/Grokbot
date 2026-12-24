"""Read a case bundle (cached records) into typed inputs with provenance.

A case is one tenant's private evidence: the registry entry plus independent source
blocks. Each block declares the ids it was read under and when it was collected. Blocks
are validated one by one: a bad block becomes a gap, never a zero, and never stops the
others. Source text (queries, titles, notes) is data only.

Case layout (schema local_seo_case/1), every source optional:
  registry      tenant, location ids, place id / cid, domain, phone, brand names, nation
  catalogue     services, zones, known_places, notes            (onboarding, site, Nik)
  onboarding    services with main/do status, towns              (cross-check only)
  search_console / profile_terms / enquiries   customer language, with windows
  volumes       keyword volumes with requested and actual scope
  grids         analysis grid definitions or stored grid points
  scans         runs: pack-v2 provider payloads, or legacy Groundwork cells
  reviews       verified review total
  delivery      verified faults, profile verification
  enquiry_trends, experiments, open_actions
"""
import json
import os

from .util import EngineError, age_hours, iso, parse_instant

CASE_SCHEMA = "local_seo_case/1"
KNOWN_SOURCES = ("catalogue", "onboarding", "search_console", "profile_terms", "enquiries", "volumes", "grids", "scans",
                 "reviews", "delivery", "enquiry_trends", "experiments", "open_actions", "groundwork")
FRESH_KEY = {"scans": "scan", "volumes": "volumes", "onboarding": "onboarding", "reviews": "reviews",
             "delivery": "delivery", "search_console": "gsc", "groundwork": "groundwork"}


def load_case(path):
    p = os.path.join(path, "case.json") if os.path.isdir(path) else path
    with open(p, encoding="utf-8") as f:
        case = json.load(f)
    if case.get("schema") != CASE_SCHEMA:
        raise EngineError(f"{os.path.basename(p)}: not a {CASE_SCHEMA} bundle")
    return case


def source_report(case, now, cfg):
    """Status per source: ok, stale, missing, invalid, future. Freshness is labelled, not hidden."""
    out = {}
    sources = case.get("sources") or {}
    for name in KNOWN_SOURCES:
        block = sources.get(name)
        if block is None:
            out[name] = {"status": "missing"}
            continue
        if not isinstance(block, dict):
            out[name] = {"status": "invalid", "reason": "not an object"}
            continue
        try:
            at = parse_instant(block.get("collected_at"))
        except Exception:
            out[name] = {"status": "invalid", "reason": "collected_at unreadable or without a time zone"}
            continue
        if at is None:
            out[name] = {"status": "invalid", "reason": "collected_at missing"}
            continue
        if at > now:
            out[name] = {"status": "future", "reason": "collected after the run's as-of time; not used", "collected_at": iso(at)}
            continue
        hrs = age_hours(at, now)
        limit = cfg["freshness_hours"].get(FRESH_KEY.get(name, ""), None)
        status = "stale" if (limit is not None and hrs > limit) else "ok"
        out[name] = {"status": status, "collected_at": iso(at), "age_hours": round(hrs, 1)}
        if block.get("error"):
            out[name] = {"status": "invalid", "reason": "source recorded an error", "collected_at": iso(at)}
    for name in sources:
        if name not in KNOWN_SOURCES:
            out[name] = {"status": "ignored", "reason": "unknown source block"}
    return out


def usable(report, name):
    return report.get(name, {}).get("status") in ("ok", "stale")


def services_from(case, report):
    """Catalogue services, with contradictions against the onboarding record flagged."""
    cat = (case["sources"].get("catalogue") or {}) if usable(report, "catalogue") else {}
    services = [dict(s) for s in cat.get("services") or []]
    contradictions = []
    if usable(report, "onboarding"):
        onb = {s["name"].strip().lower(): s.get("status") for s in case["sources"]["onboarding"].get("services") or []}
        mapping = {"main": "main", "do": "offered", "offered": "offered", "dont": "declined", "no": "declined",
                   "declined": "declined"}
        for s in services:
            seen = onb.get(s["name"].strip().lower())
            if seen is None:
                if s["priority"] != "declined":
                    contradictions.append(f"{s['name']}: in the catalogue but not on the onboarding form")
                continue
            if mapping.get(seen, seen) != s["priority"]:
                contradictions.append(f"{s['name']}: catalogue says {s['priority']}, onboarding says {seen}")
        for name in onb:
            if name not in {s["name"].strip().lower() for s in services}:
                contradictions.append(f"{name}: on the onboarding form but missing from the catalogue")
    for s in services:
        s.setdefault("aliases", [])
        s.setdefault("exclusions", [])
        s.setdefault("capacity", "unknown")
        s.setdefault("value", "unknown")
        s.setdefault("evidence_ref", "catalogue")
    return services, contradictions, cat


def customer_language(case, report):
    src = case["sources"]
    out = {"gsc_queries": [], "gbp_search_terms": [], "enquiry_phrases": [], "existing_terms": []}
    if usable(report, "search_console"):
        sc = src["search_console"]
        out["gsc_queries"] = [{**q, "window": sc.get("window")} for q in sc.get("queries") or []]
    if usable(report, "profile_terms"):
        pt = src["profile_terms"]
        out["gbp_search_terms"] = [{**q, "window": pt.get("window")} for q in pt.get("terms") or []]
    if usable(report, "enquiries"):
        out["enquiry_phrases"] = list(src["enquiries"].get("phrases") or [])
    if usable(report, "groundwork"):
        out["existing_terms"] = [{"term": k["term"], "source": "groundwork_" + (k.get("source") or "keyword"),
                                  "origin": "groundwork"} for k in src["groundwork"].get("keywords") or []]
    return out


def volumes_from(case, report):
    if not usable(report, "volumes"):
        return {}
    from .util import norm_text
    out = {}
    block = case["sources"]["volumes"]
    for r in block.get("rows") or []:
        out[norm_text(r["keyword"])] = {"volume": r.get("volume"), "scope_requested": r.get("scope_requested"),
                                        "scope_actual": r.get("scope_actual"), "collected_at": block["collected_at"]}
    return out
