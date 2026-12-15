"""Cash ledger, cohort maturity and budget limits. Money is integer pence; ratios are exact until display."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

from lib.local_seo.util import UK, EngineError, parse_instant

INCOMING = ("service", "setup")


def per(total, count):
    """Pence per unit, or None when either side is unknown or there is nothing to divide by."""
    if total is None or not count:
        return None
    return int((Decimal(total) / Decimal(count)).quantize(Decimal(1), ROUND_HALF_UP))


def ledger(case, businesses=None):
    """One entry per transaction. Refunds go back to the payment they reverse."""
    tx, gaps, duplicates = {}, set(), 0
    for e in sorted(case.get("ledger") or [], key=lambda e: (parse_instant(e["observed_at"]), e["event_id"])):
        if businesses is not None and e.get("business") not in businesses:
            if e.get("business"):
                continue
            gaps.add("payment_without_business")
            continue
        if (e.get("currency") or case["currency"]) != case["currency"]:
            gaps.add("payment_in_other_currency")
            continue
        old = tx.get(e["transaction_id"])
        if old and old["amount_minor"] == e["amount_minor"] and old["type"] == e["type"] and old.get("business") == e.get("business"):
            duplicates += 1
            if e.get("state") == "settled":
                old["state"] = "settled"
            continue
        if old:
            gaps.add("transaction_conflict")
            old["conflict"] = True
            continue
        tx[e["transaction_id"]] = dict(e)
    pending = disputed = 0
    paid, refunds = {}, defaultdict(int)
    for t, e in tx.items():
        if e.get("conflict"):
            continue
        if e.get("state") != "settled":
            pending += 1
        elif e["type"] == "dispute":
            disputed += abs(e["amount_minor"])
        elif e["type"] in INCOMING and e["amount_minor"] > 0:
            paid[t] = e
    gross = {k: sum(e["amount_minor"] for e in paid.values() if e["type"] == k) for k in INCOMING}
    refund_by_type = {k: 0 for k in INCOMING}
    for t, e in tx.items():
        if e["type"] == "refund" and e.get("state") == "settled" and not e.get("conflict"):
            original = paid.get(e.get("original_transaction_id"))
            if not original or original.get("business") != e.get("business"):
                gaps.add("refund_without_payment")
                continue
            refunds[original["transaction_id"]] += abs(e["amount_minor"])
            refund_by_type[original["type"]] += abs(e["amount_minor"])
    if any(refunds[t] > paid[t]["amount_minor"] for t in refunds):
        gaps.add("refund_exceeds_payment")
    service = defaultdict(list)
    for t, e in sorted(paid.items(), key=lambda kv: parse_instant(kv[1]["occurred_at"])):
        if e["type"] == "service":
            service[e.get("business")].append({"at": e["occurred_at"], "minor": e["amount_minor"],
                                               "reversed": refunds[t] >= e["amount_minor"]})
    if pending:
        gaps.add("payments_pending")
    uncertain = gaps & {"transaction_conflict", "payment_in_other_currency", "refund_without_payment", "refund_exceeds_payment", "payment_without_business"}
    net = {k: gross[k] - refund_by_type[k] for k in INCOMING}
    return {"gross": gross, "refunds": refund_by_type, "net": net, "net_total": None if uncertain else sum(net.values()),
            "disputed_minor": disputed, "pending": pending, "duplicates_ignored": duplicates, "gaps": sorted(gaps),
            "uncertain": bool(uncertain), "service_payments": dict(service)}


def add_month(day):
    d = date.fromisoformat(day)
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    for dd in range(d.day, 27, -1):
        try:
            return date(y, m, dd).isoformat()
        except ValueError:
            continue
    return date(y, m, d.day).isoformat()


def payment_status(case, book, businesses, cfg):
    """Where each signed business stands against its own due dates."""
    # Cut-offs are exclusive, so the last complete UK day is the one before.
    today = (parse_instant(case["occurred_before"]).astimezone(UK) - timedelta(microseconds=1)).date()
    grace = timedelta(days=cfg["payment_grace_days"])
    rows = []
    for s in sorted(case.get("subscriptions") or [], key=lambda s: (s["business"], s["signed"])):
        if s["business"] not in businesses or any(r["business"] == s["business"] for r in rows):
            continue
        pays = book["service_payments"].get(s["business"], [])
        kept = [p for p in pays if not p["reversed"]]
        due = date.fromisoformat(s["service_due"]) if s.get("service_due") else None
        second = date.fromisoformat(add_month(s["service_due"])) if due else None
        cancelled = parse_instant(s["cancelled_at"]).astimezone(UK).date() if s.get("cancelled_at") else None
        if kept:
            state = "paid"
        elif pays:
            state = "refunded"
        elif due is None:
            state = "due_date_unknown"
        elif cancelled:
            state = "cancelled"
        elif due > today:
            state = "not_due"
        elif today <= due + grace:
            state = "in_grace"
        else:
            state = "unresolved"
        rows.append({"business": s["business"], "state": state, "due": s.get("service_due"),
                     "first_due_mature": bool(due and due + grace < today),
                     "second_due_mature": bool(second and second + grace < today),
                     "second_paid": len(kept) >= 2, "status": s.get("status"), "monthly_minor": s.get("monthly_minor"),
                     "active_paid": bool(kept) and not cancelled and (s.get("status") or "active") == "active"})
    return rows


def run_rate(rows):
    """Monthly value of subscriptions that have actually paid and are still active. None if any price is unknown."""
    live = [r for r in rows if r["active_paid"]]
    if any(r["monthly_minor"] is None for r in live):
        return None
    return sum(r["monthly_minor"] for r in live)


# ---- planning limits ----

def media_limit(pay_share, contribution_minor, per_prospect_cost_minor, reserve_minor):
    """Most that can be paid in media per new prospect. Any unknown input gives None."""
    if None in (pay_share, contribution_minor, per_prospect_cost_minor, reserve_minor):
        return None
    p = Decimal(str(pay_share))
    if not 0 <= p <= 1:
        raise EngineError("share must be between 0 and 1")
    return int((p * contribution_minor - per_prospect_cost_minor - reserve_minor).to_integral_value(ROUND_FLOOR))


def intake(spend_minor, cost_per_prospect_minor, signup_share):
    """(prospects, setups) for one scenario, unrounded."""
    if None in (spend_minor, cost_per_prospect_minor, signup_share) or cost_per_prospect_minor <= 0:
        return None
    n = Decimal(spend_minor) / Decimal(cost_per_prospect_minor)
    return n, n * Decimal(str(signup_share))


def whole(value, up=False):
    return int(value.to_integral_value(ROUND_CEILING if up else ROUND_FLOOR))


def setup_slots(weekly_hours, committed_hours, contingency_hours, backlog_hours, hours_per_setup):
    if None in (weekly_hours, committed_hours, contingency_hours, backlog_hours, hours_per_setup) or Decimal(str(hours_per_setup)) <= 0:
        return None
    left = sum((Decimal(str(x)) * s for x, s in ((weekly_hours, 1), (committed_hours, -1), (contingency_hours, -1), (backlog_hours, -1))), Decimal(0))
    return max(0, whole(left / Decimal(str(hours_per_setup))))


def capacity_ceiling(slots, planning_signup_share, high_volume_cost_minor, non_paid_prospects=0, committed_minor=0):
    """Most media the free setup slots can absorb over the period. A ceiling, not a target."""
    if None in (slots, planning_signup_share, high_volume_cost_minor, non_paid_prospects, committed_minor):
        return None
    share = Decimal(str(planning_signup_share))
    if share <= 0:
        return None
    prospects = max(Decimal(0), Decimal(slots) / share - non_paid_prospects)
    return max(0, whole(prospects * high_volume_cost_minor) - committed_minor)


def compare_offers(control, variant):
    """Contribution per eligible business from assignment, non-buyers included. Inputs are realised totals."""
    out = {}
    for name, arm in (("control", control), ("variant", variant)):
        known = arm.get("eligible") and arm.get("contribution_60d_minor") is not None and arm.get("mature")
        out[name] = per(arm["contribution_60d_minor"], arm["eligible"]) if known else None
    both = None not in out.values()
    return {**out, "difference_minor": out["variant"] - out["control"] if both else None,
            "verdict": "compare_with_uncertainty" if both else "pending"}


def split_fee(total_minor, parts):
    base, extra = divmod(total_minor, parts)
    return [base + (i < extra) for i in range(parts)]
