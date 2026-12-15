"""Typed contracts for a private snapshot. A missing field is unknown, never zero."""
from datetime import date

from lib.local_seo.util import EngineError, parse_instant

from . import FIXTURE_VERSION, SCHEMA_VERSION

STR, INT, BOOL, DAY, AT = "str", "int", "bool", "day", "day_or_instant"
# field: (type, required)
ROWS = {
    "mappings": {"business": (STR, 1), "source": (STR, 1), "source_ref": (STR, 1), "basis": (STR, 1), "effective_from": (DAY, 0),
                 "effective_to": (DAY, 0)},
    "register": {"client": (STR, 1), "status": (STR, 0), "billing_state": (STR, 0), "monthly_minor": (INT, 0), "customer": (STR, 0),
                 "subscription": (STR, 0), "observed_at": (AT, 1)},
    "contract_items": {"subscription": (STR, 1), "item": (STR, 1), "customer": (STR, 1), "state": (STR, 1), "unit_minor": (INT, 0),
                       "quantity": (INT, 0), "interval": (STR, 1), "interval_count": (INT, 0), "discount_bps": (INT, 0), "discount_minor": (INT, 0),
                       "discount_until": (DAY, 0), "class": (STR, 1), "currency": (STR, 0), "trial_end": (DAY, 0), "cancel_at": (DAY, 0),
                       "ended_at": (DAY, 0), "renews_on": (DAY, 0), "billing_day": (INT, 0), "mode": (STR, 0), "account": (STR, 0), "note": (STR, 0), "observed_at": (AT, 1)},
    "invoices": {"invoice": (STR, 1), "subscription": (STR, 0), "customer": (STR, 0), "state": (STR, 1), "total_minor": (INT, 0),
                 "paid_minor": (INT, 0), "remaining_minor": (INT, 0), "credit_minor": (INT, 0), "offline": (BOOL, 0), "latest": (BOOL, 0),
                 "service_from": (DAY, 0), "service_to": (DAY, 0), "due": (DAY, 0), "currency": (STR, 0), "observed_at": (AT, 1)},
    "allocations": {"payment": (STR, 1), "invoice": (STR, 1), "line": (STR, 0), "minor": (INT, 1), "observed_at": (AT, 1)},
    "movements": {"event": (STR, 1), "transaction": (STR, 1), "kind": (STR, 1), "signed_minor": (INT, 1), "state": (STR, 1), "currency": (STR, 0),
                  "customer": (STR, 0), "parent": (STR, 0), "state_at": (AT, 0), "occurred_at": (AT, 1), "observed_at": (AT, 1)},
    "balance": {"balance_ref": (STR, 1), "type": (STR, 1), "net_minor": (INT, 1), "currency": (STR, 0), "payout": (STR, 0),
                "occurred_at": (AT, 1), "observed_at": (AT, 1)},
    "payouts": {"payout": (STR, 1), "minor": (INT, 1), "state": (STR, 1), "arrives": (DAY, 0), "currency": (STR, 0), "observed_at": (AT, 1)},
    "bank": {"bank_ref": (STR, 1), "minor": (INT, 1), "payout": (STR, 0), "currency": (STR, 0), "occurred_at": (AT, 1), "observed_at": (AT, 1)},
    "costs": {"ref": (STR, 1), "supplier": (STR, 1), "evidence": (STR, 1), "family": (STR, 1), "minor": (INT, 0), "currency": (STR, 0),
              "receipt": (STR, 0), "business": (STR, 0), "paid_on": (DAY, 1), "service_month": (STR, 0), "estimated": (BOOL, 0), "observed_at": (AT, 1)},
    "plan": {"ref": (STR, 1), "label": (STR, 0), "minor": (INT, 1), "first": (DAY, 0), "every": (STR, 1), "until": (DAY, 0),
             "certainty": (STR, 1), "commitment": (STR, 0), "assumed": (BOOL, 0)},
}
STATES = {"active", "trialing", "past_due", "unpaid", "paused", "incomplete", "incomplete_expired", "canceled"}
INCOME = ("service", "setup", "job_fee", "usage", "unallocated")
KINDS = {*INCOME, "fee", "refund", "dispute", "dispute_reversal", "payout"}
MOVE_STATES = {"settled", "pending", "failed", "open", "won", "lost"}
EVIDENCE = {"template", "receipt", "card", "bank", "usage", "processor", "platform", "control"}
FAMILIES = {"delivery", "shared", "acquisition", "payment_fee", "one_off", "unmatched"}
VERIFIED = {"stripe_customer_id", "subscription_id", "onboarding_customer_id", "owner_confirmed"}
SOURCES = ("register", "subscriptions", "invoices", "payments", "fees", "processor", "bank", "costs", "plan", "time")
# Fields that say which row is the same thing seen again
KEYS = {"register": ("client",), "contract_items": ("subscription", "item"), "invoices": ("invoice",), "payouts": ("payout",),
        "allocations": ("payment", "invoice", "line"), "balance": ("balance_ref",), "bank": ("bank_ref",), "costs": ("ref",)}


def _bad(kind, v):
    if kind == STR:
        return not isinstance(v, str) or not v.strip()
    if kind == INT:
        return not isinstance(v, int) or isinstance(v, bool)
    if kind == BOOL:
        return not isinstance(v, bool)
    try:
        if isinstance(v, str) and len(v) == 10:
            date.fromisoformat(v)
            return False
        return kind == DAY or parse_instant(v) is None
    except (ValueError, TypeError, AttributeError, EngineError):
        return True


def errors(case):
    out = [] if case.get("schema") == SCHEMA_VERSION else [f"schema must be {SCHEMA_VERSION}"]
    out += [f"{k} is missing" for k in ("currency", "default_as_of", "sources") if not case.get(k)]
    out += [f"sources.{n} is unknown" for n in case.get("sources") or {} if n not in SOURCES]
    for table, spec in ROWS.items():
        rows = case.get(table)
        if rows is None:
            continue
        if not isinstance(rows, list):
            out.append(f"{table} must be a list")
            continue
        for i, row in enumerate(rows):
            if set(row) - set(spec):
                out.append(f"{table}[{i}] unexpected fields {sorted(set(row) - set(spec))}")
            for f, (kind, need) in spec.items():
                v = row.get(f)
                if v is None:
                    out += [f"{table}[{i}].{f} is missing"] if need else []
                elif _bad(kind, v):
                    out.append(f"{table}[{i}].{f} is not a valid {kind}")
    for table, field, allowed in (("contract_items", "state", STATES), ("movements", "kind", KINDS), ("movements", "state", MOVE_STATES),
                                  ("costs", "evidence", EVIDENCE), ("costs", "family", FAMILIES), ("contract_items", "class", {"fixed", "variable", "one_off"}),
                                  ("plan", "every", {"once", "day", "week", "month"}), ("plan", "certainty", {"expected", "conditional"})):
        out += [f"{table}[{i}].{field} is unknown" for i, r in enumerate(case.get(table) or []) if r.get(field) not in allowed]
    for i, r in enumerate(case.get("movements") or []):
        n, k = r.get("signed_minor"), r.get("kind")
        if isinstance(n, int) and ((k in INCOME or k == "dispute_reversal") and n < 0 or k in ("fee", "refund", "dispute", "payout") and n > 0):
            out.append(f"movements[{i}] has the wrong sign for {k}")
    for i, r in enumerate(case.get("contract_items") or []):
        if any(isinstance(r.get(f), int) and r[f] < low for f, low in (("quantity", 0), ("interval_count", 1), ("unit_minor", 0), ("discount_minor", 0))) \
                or not 0 <= (r.get("discount_bps") or 0) <= 10000 or not 1 <= (r.get("billing_day") or 1) <= 31:
            out.append(f"contract_items[{i}] has an impossible price")
    return out


def validate(case):
    found = errors(case)
    if found:
        raise EngineError("snapshot rejected: " + "; ".join(found[:5]) + (f" (+{len(found) - 5} more)" if len(found) > 5 else ""))
    return case


def upgrade(raw):
    if raw.get("schema") == SCHEMA_VERSION:
        return validate(raw)
    if raw.get("version") == FIXTURE_VERSION:
        return validate(_billing_fixture(raw["inputs"]["billing"]))
    raise EngineError("unsupported snapshot schema")


def _billing_fixture(rows):
    """The fixture's billing rows as a snapshot. Its other cases are independent and are never merged into this one."""
    seen, later = "2026-12-15T09:00:00Z", "2026-12-15T10:00:00Z"
    return {
        "schema": SCHEMA_VERSION, "synthetic": True, "currency": "GBP", "default_as_of": later,
        "sources": {n: {"complete": True} for n in ("register", "subscriptions", "invoices")},
        "mappings": [{"business": f"B-{r['ref']}", "source": "stripe", "source_ref": r["ref"], "basis": "stripe_customer_id"}
                     for r in rows if r["customer_match"]],
        "register": [{k: v for k, v in {"client": f"B-{r['ref']}", "status": "active", "billing_state": r["legacy_state"],
                                        "monthly_minor": r["legacy_monthly_minor"], "customer": r["ref"],
                                        "subscription": r["ref"] if r["legacy_state"] else None, "observed_at": seen}.items() if v is not None}
                     for r in rows if r["customer_match"]],
        "contract_items": [{"subscription": r["ref"], "item": "1", "customer": r["ref"], "state": r["state"], "unit_minor": r["monthly_minor"],
                            "interval": "month", "class": "fixed", "observed_at": seen} for r in rows],
        "invoices": [{"invoice": f"I-{r['ref']}", "subscription": r["ref"], "customer": r["ref"], "latest": True, "observed_at": seen,
                      "state": "open" if r["latest_invoice_remaining_minor"] else "paid", "paid_minor": r["latest_invoice_paid_minor"],
                      "remaining_minor": r["latest_invoice_remaining_minor"]} for r in rows]}
