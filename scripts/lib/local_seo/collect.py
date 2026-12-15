"""Point-level evidence: normalise provider payloads into observations, replay fixtures,
and a live adapter that is disabled in this candidate.

Pack and Maps stay separate. A Maps rank never fills a pack gap. A failed organic request
is unknown, not a miss. A valid page without a pack is "no pack", not a miss either, but it
does count as zero exposure (spec section 10).

Matching (spec section 09). DataForSEO organic local_pack items carry a cid and no
place_id (checked against the provider documentation, 14 Dec 2026). The legacy scanner
therefore never matched pack entries on Place ID and fell back to phone, domain or a name
substring. Here a pack entry is the target only on a verified cid or place_id, or on BOTH
a matching normalised phone and a matching domain. Partial agreement is ambiguous. A
stable id that disagrees is a conflict, whatever the name says.
"""
import json
import os

from .util import EngineError, norm_domain, norm_phone, norm_text

METHOD_VERSION = "pack-v2"


class DisabledAdapter(EngineError):
    pass


def _match(entry, target):
    """(method, detail) for one result entry."""
    t_place, t_cid = target.get("place_id"), target.get("cid")
    e_place, e_cid = entry.get("place_id"), entry.get("cid")
    if (t_place and e_place and e_place != t_place) or (t_cid and e_cid and str(e_cid) != str(t_cid)):
        phone_hit = norm_phone(entry.get("phone")) and norm_phone(entry.get("phone")) == norm_phone(target.get("phone"))
        return ("conflict" if phone_hit or norm_domain(entry.get("domain")) == norm_domain(target.get("domain")) else "none"), \
            "stable id belongs to another listing"
    if t_place and e_place == t_place:
        return "place_id", None
    if t_cid and e_cid and str(e_cid) == str(t_cid):
        return "cid", None
    phone = norm_phone(target.get("phone")) and norm_phone(entry.get("phone")) == norm_phone(target.get("phone"))
    domain = norm_domain(target.get("domain")) and norm_domain(entry.get("domain")) == norm_domain(target.get("domain"))
    if phone and domain and not target.get("shared_phone") and not target.get("shared_domain"):
        return "phone_and_domain", None
    name = norm_text(target.get("name")) and norm_text(target.get("name")) in norm_text(entry.get("title"))
    if phone or domain or name:
        return "ambiguous", "partial agreement only (" + ", ".join(
            x for x, ok in (("phone", phone), ("domain", domain), ("name", name)) if ok) + ")"
    return "none", None


def _entry(i, n):
    return {"rank": n, "title": i.get("title"), "place_id": i.get("place_id"), "cid": i.get("cid"),
            "domain": norm_domain(i.get("domain")), "rating": (i.get("rating") or {}).get("value"),
            "reviews": (i.get("rating") or {}).get("votes_count")}


def normalise_point(request, organic, maps, target, collected_at):
    """request: {keyword, lat, lng, device, language, depth}. organic/maps: provider task dicts or None."""
    obs = {"pack_status": "error", "pack_rank": None, "pack_null_reason": "error", "pack_entries": [], "paid_entries": [],
           "maps_status": "not_requested", "maps_rank": None, "raw_maps_rank": None, "maps_entries": [],
           "provider_depth": request.get("depth"), "zoom": None, "match_method": "none", "match_detail": None,
           "cost": 0.0, "cost_state": "none", "collected_at": collected_at, "status": "error", "checks": []}
    costs = []
    if organic is not None:
        costs.append(organic.get("cost"))
        result = (organic.get("result") or [None])[0] if organic.get("status_code") == 20000 else None
        if result is None:
            obs["checks"].append(f"organic task {organic.get('status_code')}")
        else:
            data = organic.get("data") or {}
            mismatch = [k for k, want in (("keyword", request["keyword"]), ("device", request.get("device", "mobile")),
                                          ("language_code", request.get("language", "en")))
                        if norm_text(result.get(k) or data.get(k)) != norm_text(want)]
            if mismatch:
                obs["status"], obs["pack_status"], obs["pack_null_reason"] = "ambiguous", "ambiguous", "ambiguous"
                obs["checks"].append(f"returned {mismatch} differ from the request")
            else:
                packs = [i for i in (result.get("items") or []) if i.get("type") == "local_pack"]
                unpaid = [i for i in packs if not i.get("is_paid") and i.get("title")]
                obs["paid_entries"] = [_entry(i, n + 1) for n, i in enumerate(i for i in packs if i.get("is_paid"))]
                obs["pack_entries"] = [_entry(i, n + 1) for n, i in enumerate(unpaid)]
                if not unpaid:
                    obs.update(status="valid", pack_status="no_pack", pack_null_reason="no_pack")
                else:
                    found, ambiguous, conflict = None, [], False
                    for n, i in enumerate(unpaid):
                        method, detail = _match(i, target)
                        if method in ("place_id", "cid", "phone_and_domain"):
                            found = (n + 1, method)
                            break
                        if method == "ambiguous":
                            ambiguous.append(detail)
                        if method == "conflict":
                            conflict = True
                    if found:
                        obs.update(status="valid", pack_status="hit" if found[0] <= 3 else "absent",
                                   pack_rank=found[0], pack_null_reason=None, match_method=found[1])
                    elif ambiguous:
                        obs.update(status="ambiguous", pack_status="ambiguous", pack_null_reason="ambiguous",
                                   match_method="ambiguous", match_detail=ambiguous[0])
                    else:
                        obs.update(status="valid", pack_status="absent", pack_null_reason=None,
                                   match_method="conflict" if conflict else "none")
    if maps is not None:
        costs.append(maps.get("cost"))
        result = (maps.get("result") or [None])[0] if maps.get("status_code") == 20000 else None
        obs["zoom"] = maps.get("zoom")
        if result is None:
            obs["maps_status"] = "error"
        else:
            items = [i for i in (result.get("items") or []) if i.get("type") != "maps_paid_item" and i.get("title")]
            obs["maps_entries"] = [_entry(i, n + 1) for n, i in enumerate(items)]
            if not items:
                obs["maps_status"] = "no_results"
            else:
                hit = next(((n + 1) for n, i in enumerate(items) if _match(i, target)[0] in ("place_id", "cid", "phone_and_domain")), None)
                obs["maps_status"] = "found" if hit else "not_found_within_depth"
                obs["maps_rank"] = obs["raw_maps_rank"] = hit
    known = [c for c in costs if isinstance(c, (int, float))]
    if costs:
        obs["cost"] = round(sum(known), 6) if known else None
        obs["cost_state"] = "charged" if len(known) == len(costs) else "unknown"
    # Old consumers read one combined number; keep it, clearly derived.
    obs["display_position"] = obs["pack_rank"] if obs["pack_status"] == "hit" else (
        max(4, obs["raw_maps_rank"]) if obs["raw_maps_rank"] else None)
    return obs


def legacy_point(position, no_results, scan_failed_points):
    """A Groundwork runScan cell: one combined number. Pack and Maps cannot be separated.

    1-3 was a pack hit matched by place id, phone, domain or a name substring (unverified).
    4+ was a pack miss plus a Maps rank. Null was a pack miss and Maps miss OR a thrown
    error; it is a valid miss only when the scan's own counters show no failed lookups.
    """
    base = {"maps_status": "legacy", "maps_rank": None, "raw_maps_rank": None, "provider_depth": None, "zoom": None,
            "match_method": "legacy_unverified", "cost": None, "cost_state": "unknown", "pack_entries": [],
            "paid_entries": [], "display_position": position}
    if position is not None and position <= 3:
        return {**base, "status": "valid", "pack_status": "legacy_hit", "pack_rank": position, "pack_null_reason": None}
    if position is not None:
        return {**base, "status": "valid", "pack_status": "legacy_miss", "pack_rank": None, "pack_null_reason": None,
                "raw_maps_rank": position if position > 4 else None}
    if scan_failed_points == 0:
        return {**base, "status": "valid", "pack_status": "legacy_miss", "pack_rank": None,
                "pack_null_reason": None,
                "maps_status": "no_results" if no_results else "legacy"}
    return {**base, "status": "error", "pack_status": "error", "pack_rank": None, "pack_null_reason": "legacy_unresolved"}


class ReplayCollector:
    """Reads recorded provider payloads. Never touches the network."""

    def __init__(self, directory):
        self.directory = directory

    def payloads(self, run_name):
        path = os.path.join(self.directory, f"{run_name}.json")
        if not os.path.exists(path):
            raise EngineError(f"no recorded run {run_name}")
        with open(path, encoding="utf-8") as f:
            return json.load(f)


class LiveCollector:
    """Paid collection. Disabled: every entry point refuses before any request is built.

    Activation needs a separate release decision, an approved signed plan, a reservation
    ledger with a funding cap and a verified price. None of that is granted here.
    """

    def __init__(self, cfg, ledger=None):
        self.cfg, self.ledger = cfg, ledger

    def dispatch(self, plan, *_, **__):
        if not self.cfg.get("live_enabled"):
            raise DisabledAdapter("live collection is disabled in this candidate (config live_enabled=false)")
        if not plan.get("approval") or not plan["approval"].get("signed_by"):
            raise DisabledAdapter("plan is unsigned; no paid task may start")
        if self.ledger is None:
            raise DisabledAdapter("no reservation ledger; no paid task may start")
        raise DisabledAdapter("live dispatch is intentionally not wired in this release candidate")


class GhlWriter:
    """Any write to GHL, a Google profile or a client. Always refuses."""

    def write(self, *_, **__):
        raise DisabledAdapter("external writes are disabled; recommendations stay private until approved")
