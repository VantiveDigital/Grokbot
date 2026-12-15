"""Tenant and location identity. Names never join records; verified ids do.

The private registry entry is the authority. Every source block declares the ids it was
read under. A declared id that disagrees with the registry is a conflict and holds that
account only. A source that shares no strong id with the registry is left out as
unverified. Portfolio checks stop two tenants claiming the same strong id.
"""
from .util import norm_domain, norm_text

STRONG = ("groundwork_client_id", "groundwork_location_id", "gbp_location_id", "place_id", "cid")
WEAK = ("domain", "ghl_location_id", "main_town")
# Sources keyed by something other than a profile: a weak id is enough when it is the source's own key.
SOURCE_KEYS = {"search_console": ("domain",), "ghl": ("ghl_location_id",),
               "volumes": ("main_town",)}  # search volume is a fact about a town, not a client


def registry_ids(reg):
    ids = {k: reg.get(k) or None for k in STRONG + WEAK}
    ids["domain"] = norm_domain(reg.get("domain") or reg.get("website"))
    ids["main_town"] = norm_text(reg.get("main_town")) or None
    ids["place_id"] = reg.get("place_id") or reg.get("google_place_id") or None
    return ids


def check_source(reg_ids, name, declared):
    """Return (status, detail). status: ok, conflict, unverified."""
    if not declared:
        return "unverified", f"{name}: declares no ids"
    conflicts, strong_match = [], False
    for k, v in declared.items():
        if v in (None, ""):
            continue
        mine = reg_ids.get(k)
        v = norm_domain(v) if k == "domain" else norm_text(v) if k == "main_town" else v
        if mine is None:
            continue
        if v != mine:
            conflicts.append(k)
        elif k in STRONG or k in SOURCE_KEYS.get(name, ()):
            strong_match = True
    if conflicts:
        return "conflict", f"{name}: {', '.join(sorted(conflicts))} disagree with the registry"
    if not strong_match:
        return "unverified", f"{name}: no strong id matches the registry"
    return "ok", None


def resolve(case):
    """Identity block for one case. held=True means nothing from this account may be used."""
    reg = case.get("registry") or {}
    tenant = reg.get("tenant") or reg.get("slug")
    out = {"tenant": tenant, "location_id": reg.get("groundwork_location_id") or reg.get("location_ref"),
           "held": False, "conflicts": [], "unverified_sources": [], "warnings": [], "source_status": {}}
    if not tenant or not out["location_id"]:
        out["held"] = True
        out["conflicts"].append("registry: tenant or location id missing")
        return out
    ids = registry_ids(reg)
    if not any(ids[k] for k in STRONG):
        out["held"] = True
        out["conflicts"].append("registry: no strong id (place id, profile or Groundwork id)")
        return out
    for name, block in sorted((case.get("sources") or {}).items()):
        if block is None:
            out["source_status"][name] = "missing"
            continue
        status, detail = check_source(ids, name, block.get("ids"))
        out["source_status"][name] = status
        if status == "conflict":
            out["conflicts"].append(detail)
        elif status == "unverified":
            out["unverified_sources"].append(detail)
    if out["conflicts"]:
        out["held"] = True
    if reg.get("report_recipient_ref") and reg.get("report_recipient_ref") == reg.get("agency_contact_ref"):
        out["warnings"].append("report recipient is recorded as the agency sales contact; confirm before any report")
    out["ids_public"] = {"place_id_known": bool(ids["place_id"]), "cid_known": bool(ids["cid"]),
                         "domain": ids["domain"]}
    return out


def portfolio_collisions(cases):
    """Strong ids claimed by more than one tenant. Every tenant involved is held."""
    owners = {}
    for case in cases:
        reg = case.get("registry") or {}
        tenant = reg.get("tenant") or reg.get("slug")
        for k, v in registry_ids(reg).items():
            if k in STRONG and v:
                owners.setdefault((k, v), set()).add(tenant)
    held = {}
    for (k, _), tenants in owners.items():
        if len(tenants) > 1:
            for t in tenants:
                held.setdefault(t, []).append(f"{k} shared with {', '.join(sorted(tenants - {t}))}")
    return held
