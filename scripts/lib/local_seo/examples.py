"""One valid and one invalid example per record contract (spec section 05). Synthetic only.

`write(directory)` exports each schema as <Name>.schema.json with <Name>.valid.json and
<Name>.invalid.json beside it, so any standard JSON Schema tool can check them too.
"""
import copy
import json
import os

from . import SCHEMA_VERSION
from .schemas import SCHEMAS, errors

_B = {"schema_version": SCHEMA_VERSION, "tenant": "fellside-roofing", "location_id": "gw-loc-roof-1"}

VALID = {
    "Location": {**_B, "profile_ref": "gbp-loc-roof-1", "place_id": "ChIJsyntheticRoof01", "cid": "100000000000000001",
                 "business_type": "service_area", "timezone": "Europe/London", "nation": "England",
                 "service_zones": [{"name": "Preston", "served": True, "source": "onboarding"},
                                   {"name": "Blackpool", "served": False, "source": "owner_note"}]},
    "Service": {**_B, "service_id": "roof_repair", "name": "Roof repair", "aliases": ["roof repairs", "roofer"],
                "exclusions": ["roofing jobs"], "priority": "main", "capacity": "confirmed", "value": "high",
                "evidence_ref": "onboarding:2026-11-02"},
    "Term": {**_B, "term_id": "term_abc123", "exact_text": "roof repair preston", "intent": "hire",
             "service_id": "roof_repair", "geo_scope": "explicit:preston", "role": "anchor",
             "rationale": "fit 5/5; intent 5/5; demand 4/5; reachable 3/5; evidence 4/5"},
    "Grid": {**_B, "grid_id": "grid_0123456789ab", "centre_ref": "base-town-centre", "point_hash": "pts_0123456789abcdef",
             "mask_hash": "mask_none", "size": 7, "half_width_km": 5.0, "spacing_km": 1.667, "corner_km": 7.071,
             "centre_rationale": "town centre of the main served town, not the owner's address"},
    "Series": {**_B, "series_id": "ser_0123456789abcdefghij", "term_id": "term_abc123", "grid_id": "grid_0123456789ab",
               "device": "mobile", "locale": "en-GB", "method_version": "pack-v2", "surface": "organic_local_pack"},
    "Observation": {**_B, "run_id": "syn-roof-b", "series_id": "ser_0123456789abcdefghij", "point_id": "r3c6",
                    "status": "valid", "pack_status": "absent", "pack_rank": None, "pack_null_reason": None,
                    "maps_status": "found", "maps_rank": 1, "raw_maps_rank": 1, "provider_depth": 10, "zoom": 17,
                    "match_method": "none", "cost": 0.004, "cost_state": "charged",
                    "collected_at": "2026-12-01T09:00:00Z", "display_position": 4},
    "Decision": {**_B, "issue_id": "fellside-roofing/gw-loc-roof-1/review_gap/all", "evidence_refs": ["syn-roof-b"],
                 "owner": "Client Success", "action": "Ask recent customers for a genuine review by text.",
                 "mechanism": "Prominence", "due_at": "2027-01-11", "state": "proposed",
                 "success_test": "Review count reaches 19 with no request filtering.", "kind": "review_gap",
                 "rank": "primary", "service_id": None},
    "Outcome": {**_B, "decision_id": "exp_0123456789ab", "baseline_ids": ["syn-roof-a"], "followup_ids": ["syn-roof-b"],
                "confounders": [], "verdict": "promising", "reason": "target metric improved with usable coverage"},
}

# Each invalid example breaks one rule that matters, with the rule named.
INVALID = {
    "Location": ("timezone must be Europe/London", {"timezone": "UTC"}),
    "Service": ("capacity has a closed vocabulary", {"capacity": "probably"}),
    "Term": ("geo scope must be implicit, near_me or explicit:<place>", {"geo_scope": "nationwide"}),
    "Grid": ("half width must be at least 0.1 km", {"half_width_km": 0}),
    "Series": ("locale must look like en-GB", {"locale": "english"}),
    "Observation": ("a Maps rank cannot be written as a pack status", {"pack_status": "maps_1"}),
    "Decision": ("a decision needs at least one evidence reference", {"evidence_refs": []}),
    "Outcome": ("verdict has a closed vocabulary", {"verdict": "success"}),
}


def invalid(name):
    why, patch = INVALID[name]
    doc = copy.deepcopy(VALID[name])
    doc.update(patch)
    return why, doc


def check():
    """[(name, valid_errors, invalid_errors)]. Valid must have none; invalid must have some."""
    return [(n, errors(SCHEMAS[n], VALID[n]), errors(SCHEMAS[n], invalid(n)[1])) for n in SCHEMAS]


def write(directory):
    os.makedirs(directory, exist_ok=True)
    for name, schema in SCHEMAS.items():
        why, bad = invalid(name)
        for suffix, doc in (("schema", schema), ("valid", VALID[name]), ("invalid", {"_why_invalid": why, **bad})):
            with open(os.path.join(directory, f"{name}.{suffix}.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(doc, f, indent=2, sort_keys=True)
                f.write("\n")
    return sorted(os.listdir(directory))
