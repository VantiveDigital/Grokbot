"""Machine-readable record contracts (JSON Schema draft 2020-12 subset) and a small validator.

The validator covers the keywords these schemas use: type (with null), enum, const,
required, properties, additionalProperties, items, minimum, maximum, minLength,
pattern, minItems. It exists so the engine needs no new dependency; the same files
validate with any standard JSON Schema tool.
"""
import re

from . import SCHEMA_VERSION

NULLABLE_STR = {"type": ["string", "null"]}
NULLABLE_INT = {"type": ["integer", "null"]}
NULLABLE_NUM = {"type": ["number", "null"]}
ID = {"type": "string", "minLength": 3}
INSTANT = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"}
DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}
NULL_REASON = {"enum": [None, "unavailable", "delayed", "masked", "ambiguous", "error", "incomplete",
                        "not_requested", "not_found_within_depth", "no_pack", "legacy_unresolved"]}

BASE = {"schema_version": {"const": SCHEMA_VERSION}, "tenant": ID, "location_id": ID}


def record(name, fields, required):
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": f"local_seo/{name}",
            "title": name, "type": "object", "additionalProperties": False,
            "properties": {**BASE, **fields}, "required": ["schema_version", "tenant", "location_id", *required]}


SCHEMAS = {
    "Location": record("Location", {
        "profile_ref": NULLABLE_STR, "place_id": NULLABLE_STR, "cid": NULLABLE_STR,
        "business_type": {"enum": ["service_area", "storefront", "hybrid", "unknown"]},
        "timezone": {"const": "Europe/London"},
        "nation": {"enum": ["England", "Scotland", "Wales", "Northern Ireland", None]},
        "service_zones": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                          "properties": {"name": {"type": "string", "minLength": 1}, "served": {"type": "boolean"},
                                         "source": {"type": "string"}}, "required": ["name", "served", "source"]}},
    }, ["profile_ref", "place_id", "business_type", "timezone", "service_zones"]),
    "Service": record("Service", {
        "service_id": ID, "name": {"type": "string", "minLength": 1},
        "aliases": {"type": "array", "items": {"type": "string"}},
        "exclusions": {"type": "array", "items": {"type": "string"}},
        "priority": {"enum": ["main", "offered", "declined", "unknown"]},
        "capacity": {"enum": ["confirmed", "unknown", "none"]},
        "value": {"enum": ["high", "medium", "low", "unknown"]},
        "evidence_ref": {"type": "string", "minLength": 1},
    }, ["service_id", "aliases", "exclusions", "priority", "capacity", "evidence_ref"]),
    "Term": record("Term", {
        "term_id": ID, "exact_text": {"type": "string", "minLength": 1},
        "intent": {"enum": ["hire", "price_research", "information", "employment", "diy", "supplier", "branded", "unknown"]},
        "service_id": NULLABLE_STR,
        "geo_scope": {"type": "string", "pattern": r"^(implicit|near_me|explicit:.+)$"},
        "role": {"enum": ["anchor", "opportunity", "exploration", "candidate", "branded_diagnostic", "excluded", "withheld"]},
        "rationale": {"type": "string", "minLength": 1},
    }, ["term_id", "exact_text", "intent", "service_id", "geo_scope", "role", "rationale"]),
    "Grid": record("Grid", {
        "grid_id": ID, "centre_ref": {"type": "string", "minLength": 1}, "point_hash": ID, "mask_hash": ID,
        "size": {"type": "integer", "minimum": 3}, "half_width_km": {"type": "number", "minimum": 0.1},
        "spacing_km": {"type": "number"}, "corner_km": {"type": "number"}, "centre_rationale": {"type": "string"},
    }, ["grid_id", "centre_ref", "point_hash", "mask_hash", "size", "half_width_km"]),
    "Series": record("Series", {
        "series_id": ID, "term_id": ID, "grid_id": ID, "device": {"enum": ["mobile", "desktop"]},
        "locale": {"type": "string", "pattern": r"^[a-z]{2}-[A-Z]{2}$"}, "method_version": ID,
        "surface": {"enum": ["organic_local_pack", "maps", "legacy_combined"]},
    }, ["series_id", "term_id", "grid_id", "device", "locale", "method_version"]),
    "Observation": record("Observation", {
        "run_id": ID, "series_id": ID, "point_id": {"type": "string", "pattern": r"^r\d+c\d+$"},
        "status": {"enum": ["valid", "error", "ambiguous", "masked", "incomplete"]},
        "pack_status": {"enum": ["hit", "absent", "no_pack", "error", "ambiguous", "legacy_hit", "legacy_miss", "not_requested"]},
        "pack_rank": NULLABLE_INT, "pack_null_reason": NULL_REASON,
        "maps_status": {"enum": ["found", "not_found_within_depth", "no_results", "error", "not_requested", "legacy"]},
        "maps_rank": NULLABLE_INT, "raw_maps_rank": NULLABLE_INT, "provider_depth": NULLABLE_INT, "zoom": NULLABLE_INT,
        "match_method": {"enum": ["place_id", "cid", "phone_and_domain", "legacy_unverified", "none", "conflict", "ambiguous"]},
        "cost": NULLABLE_NUM, "cost_state": {"enum": ["charged", "estimated", "reserved_unreconciled", "none", "unknown"]},
        "collected_at": INSTANT, "display_position": NULLABLE_INT,
    }, ["run_id", "series_id", "point_id", "status", "pack_status", "pack_rank", "maps_status", "match_method", "cost", "collected_at"]),
    "Decision": record("Decision", {
        "issue_id": ID, "evidence_refs": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "owner": {"enum": ["Client Success", "Operations", "Onboarding", "Doodle"]},
        "action": {"type": "string", "minLength": 1}, "mechanism": {"type": "string"},
        "due_at": DATE, "state": {"enum": ["proposed", "approved", "applied", "observing", "reviewed", "reverted", "held"]},
        "success_test": {"type": "string", "minLength": 1},
        "kind": {"type": "string"}, "rank": {"enum": ["primary", "alternative", "observe", "hold"]},
        "service_id": NULLABLE_STR,
    }, ["issue_id", "evidence_refs", "owner", "action", "due_at", "state", "success_test"]),
    "Outcome": record("Outcome", {
        "decision_id": ID, "baseline_ids": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "followup_ids": {"type": "array", "items": {"type": "string"}},
        "confounders": {"type": "array", "items": {"type": "string"}},
        "verdict": {"enum": ["promising", "mixed", "inconclusive", "no_observed_improvement", "adverse", "pending"]},
        "reason": {"type": "string"},
    }, ["decision_id", "baseline_ids", "followup_ids", "confounders", "verdict"]),
}

_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict,
          "array": list, "null": type(None)}


def _is(value, t):
    if t in ("integer", "number") and isinstance(value, bool):
        return False
    return isinstance(value, _TYPES[t])


def errors(schema, value, path="$"):
    out = []
    if "const" in schema and value != schema["const"]:
        out.append(f"{path}: expected {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{path}: {value!r} not in {schema['enum']}")
    t = schema.get("type")
    if t:
        ts = t if isinstance(t, list) else [t]
        if not any(_is(value, x) for x in ts):
            return out + [f"{path}: expected {t}"]
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            out.append(f"{path}: too short")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{path}: does not match {schema['pattern']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(f"{path}: below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            out.append(f"{path}: above {schema['maximum']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            out.append(f"{path}: needs {schema['minItems']} items")
        for i, v in enumerate(value):
            out += errors(schema.get("items", {}), v, f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                out.append(f"{path}.{k}: required")
        for k, v in value.items():
            if k in props:
                out += errors(props[k], v, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                out.append(f"{path}.{k}: not allowed")
    return out


def validate(name, value):
    errs = errors(SCHEMAS[name], value)
    if errs:
        raise ValueError(f"{name} invalid: " + "; ".join(errs[:6]))
    return value


def project(name, value):
    """Keep only the contract fields of a richer internal record, then validate."""
    keys = SCHEMAS[name]["properties"].keys()
    return validate(name, {k: value[k] for k in keys if k in value})
