"""Typed contracts for a snapshot, plus upgrades from older shapes. A missing field is never a zero."""
from datetime import date

from lib.local_seo.util import EngineError, parse_instant

from . import SCHEMA_VERSION

STR, INT, BOOL, DAY, AT, LIST, DICT = "str", "int", "bool", "day", "instant", "list", "dict"
# field: (type, required)
ROWS = {
    "ads": {"ad": (STR, 1), "account": (STR, 0), "campaign": (STR, 0), "adset": (STR, 0), "label": (STR, 0),
            "active_from": (DAY, 0), "active_to": (DAY, 0), "status": (STR, 0), "lead_path": (STR, 0)},
    "delivery": {"date": (DAY, 1), "ad": (STR, 1), "account": (STR, 0), "spend_minor": (INT, 1), "impressions": (INT, 0),
                 "link_clicks": (INT, 0), "landing_views": (INT, 0), "leads": (DICT, 0), "leads_stored": (INT, 0),
                 "max_frequency": (STR, 0), "collected_at": (AT, 0), "partial": (BOOL, 0)},
    "requests": {"request_id": (STR, 1), "contact": (STR, 0), "business": (STR, 0), "channel": (STR, 0), "ad": (STR, 0),
                 "campaign": (STR, 0), "form_lead_id": (STR, 0), "click_tag": (BOOL, 0), "pipeline_label": (STR, 0),
                 "account": (STR, 0), "location": (STR, 0), "form": (STR, 0), "test": (BOOL, 0),
                 "phone_key": (STR, 0), "email_key": (STR, 0), "occurred_at": (AT, 1), "observed_at": (AT, 1)},
    "touches": {"touch_id": (STR, 1), "contact": (STR, 1), "channel": (STR, 1), "ad": (STR, 0), "campaign": (STR, 0),
                "account": (STR, 0), "occurred_at": (AT, 1), "observed_at": (AT, 1)},
    "links": {"contact": (STR, 1), "business": (STR, 1), "basis": (STR, 1), "location": (STR, 0)},
    "stages": {"stage_id": (STR, 1), "contact": (STR, 0), "business": (STR, 0), "stage": (STR, 1), "source": (STR, 0),
               "occurred_at": (AT, 0), "observed_at": (AT, 0)},
    "subscriptions": {"subscription": (STR, 0), "business": (STR, 1), "signed": (AT, 1), "service_due": (DAY, 0),
                      "status": (STR, 0), "cancelled_at": (AT, 0), "monthly_minor": (INT, 0), "offer": (STR, 0),
                      "observed_at": (AT, 0)},
    "ledger": {"event_id": (STR, 1), "transaction_id": (STR, 1), "business": (STR, 0), "type": (STR, 1),
               "amount_minor": (INT, 1), "currency": (STR, 0), "state": (STR, 0), "original_transaction_id": (STR, 0),
               "occurred_at": (AT, 1), "observed_at": (AT, 1)},
    "platform_events": {"contact": (STR, 1), "event": (STR, 1), "sent_at": (AT, 1), "value_minor": (INT, 0)},
}
STAGES = {"attempt", "conversation", "fit_good", "fit_poor", "booked", "attended", "missed", "demo_built", "demo_viewed",
          "won", "onboarded"}
LEDGER_TYPES = {"service", "setup", "refund", "credit", "dispute", "transfer"}
VERIFIED_LINKS = {"captured_on_request", "client_contact_id", "onboarding_contact_id", "stripe_customer_id"}
SOURCES = ("delivery", "requests", "stages", "subscriptions", "ledger", "platform_events", "studies")


def _bad(kind, v):
    if kind == STR:
        return not isinstance(v, str) or not v.strip()
    if kind == INT:
        return not isinstance(v, int) or isinstance(v, bool)
    if kind == BOOL:
        return not isinstance(v, bool)
    if kind == DICT:
        return not isinstance(v, dict)
    if kind == LIST:
        return not isinstance(v, list)
    try:
        date.fromisoformat(v) if kind == DAY else parse_instant(v)
        return kind == DAY and len(v) != 10
    except (ValueError, TypeError, AttributeError, EngineError):
        return True


def errors(case):
    out = []
    if case.get("schema") != SCHEMA_VERSION:
        out.append(f"schema must be {SCHEMA_VERSION}")
    for k in ("currency", "timezone", "window"):
        if not case.get(k):
            out.append(f"{k} is missing")
    for table, spec in ROWS.items():
        rows = case.get(table)
        if rows is None:
            continue
        if not isinstance(rows, list):
            out.append(f"{table} must be a list")
            continue
        for i, row in enumerate(rows):
            extra = set(row) - set(spec)
            if extra:
                out.append(f"{table}[{i}] unexpected fields {sorted(extra)}")
            for f, (kind, need) in spec.items():
                v = row.get(f)
                if v is None:
                    if need:
                        out.append(f"{table}[{i}].{f} is missing")
                elif _bad(kind, v):
                    out.append(f"{table}[{i}].{f} is not a valid {kind}")
    for i, r in enumerate(case.get("stages") or []):
        if r.get("stage") not in STAGES:
            out.append(f"stages[{i}].stage is unknown")
        if not r.get("contact") and not r.get("business"):
            out.append(f"stages[{i}] names nobody")
    for i, r in enumerate(case.get("ledger") or []):
        if r.get("type") not in LEDGER_TYPES:
            out.append(f"ledger[{i}].type is unknown")
    for name in case.get("sources") or {}:
        if name not in SOURCES:
            out.append(f"sources.{name} is unknown")
    return out


def validate(case):
    found = errors(case)
    if found:
        raise EngineError("snapshot rejected: " + "; ".join(found[:5]) + (f" (+{len(found) - 5} more)" if len(found) > 5 else ""))
    return case


def upgrade(raw):
    """Older shapes to the current snapshot. Anything the old shape could not say stays absent."""
    schema = raw.get("schema")
    if schema == SCHEMA_VERSION:
        return validate(raw)
    if schema == "vantive.acquisition.fixture.v2":
        return validate(_from_fixture_v2(raw["inputs"]))
    raise EngineError(f"unsupported snapshot schema {schema!r}")


def _from_fixture_v2(x):
    days = sorted(d["date"] for d in x["delivery"])
    end = parse_instant(x["period_end_exclusive"])
    return {
        "schema": SCHEMA_VERSION, "synthetic": True, "currency": x["currency"], "timezone": x["timezone"],
        "window": {"from": days[0], "to_exclusive": x["period_end_exclusive"]},
        "default_as_of": x["known_before_exclusive"][0], "period_end_exclusive": end.isoformat(),
        "sources": {**{n: {"complete": True} for n in ("delivery", "requests", "subscriptions", "ledger")},
                    "stages": {"complete": True, "covers": ["fit_good", "fit_poor"]}},
        "ads": [{"ad": a} for a in sorted({d["ad"] for d in x["delivery"]})],
        "delivery": [dict(d) for d in x["delivery"]],
        "control": {"spend_minor": sum(d["spend_minor"] for d in x["delivery"])},
        # The fixture states that every request is a verified Meta touch.
        "requests": [{k: v for k, v in r.items() if v is not None} for r in x["requests"]],
        "prior_customers": list(x["prior_customers"]),
        "stages": [{"stage_id": f"{kind}-{b}", "business": b, "stage": stage, "source": "fixture"}
                   for kind, stage in (("verified_fit", "fit_good"), ("poor_fit", "fit_poor")) for b in x[kind]],
        "subscriptions": [dict(s) for s in x["subscriptions"]],
        "ledger": [{**e, "state": "settled"} for e in x["settled_ledger"]],
    }
