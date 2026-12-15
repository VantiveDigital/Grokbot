"""Retention from an opening list, and payback from cash that has actually arrived."""
from fractions import Fraction

from .money import at, bps, pence


def movement(opening, closing, seen_before=()):
    """Opening and closing monthly value per business. Items are netted per business before they are labelled."""
    o, c = ({k: v for k, v in d.items() if v} for d in (opening, closing))
    both, arrived, left, back = o.keys() & c.keys(), c.keys() - o.keys(), o.keys() - c.keys(), set(seen_before)
    parts = {"new_minor": sum(c[k] for k in arrived - back), "returned_minor": sum(c[k] for k in arrived & back),
             "expansion_minor": sum(max(0, c[k] - o[k]) for k in both), "reduction_minor": -sum(max(0, o[k] - c[k]) for k in both),
             "lost_minor": -sum(o[k] for k in left)}
    start, end = sum(o.values()), sum(c.values())
    return {"opening_count": len(o), "closing_count": len(c), "lost_count": len(left), "opening_minor": start, "closing_minor": end, **parts,
            "churn": f"{len(left)}/{len(o)}" if o else None, "gross_bps": bps(sum(min(o[k], c.get(k, 0)) for k in o), start),
            "net_bps": bps(sum(c.get(k, 0) for k in o), start), "lifetime_value_minor": None}


def retention(view):
    """Needs two dated books kept under one policy. Without them the answer is unknown, not 100%."""
    books = sorted((b for b in view.get("books") or [] if at(b["observed_at"]) < view["known_before"]), key=lambda b: b["day"])
    if len(books) < 2:
        return {"status": "not_enough_history", "reason": "needs a saved list of contracted clients at the start and end of a month"}
    if len({b["policy"] for b in books}) > 1:
        return {"status": "policy_changed_between_books"}
    out, known = [], set()
    for a, b in zip(books, books[1:]):
        known |= a["value"].keys()
        out.append({"from": a["day"], "to": b["day"], "policy": a["policy"], **movement(a["value"], b["value"], known)})
    return {"status": "measured", "periods": out}


def payback(spend_minor, flows, age_days, horizons=(30, 60, 90)):
    """flows: (days since the cohort began, pence after fees and delivery). Spend on ads that won nobody stays in."""
    if spend_minor is None or flows is None:
        return {"status": "unknown"}
    marks = []
    for h in horizons:
        got = sum(m for d, m in flows if d <= h) if age_days >= h else None
        marks.append({"day": h, "collected_minor": got, "after_spend_minor": None if got is None else got - spend_minor})
    total, first, reversed_later = 0, None, False
    for d in sorted({d for d, _ in flows if d <= age_days}):
        total += sum(m for x, m in flows if x == d)
        if first is None and total >= spend_minor:
            first = d
        reversed_later = first is not None and total < spend_minor
    return {"status": "measured", "spend_minor": spend_minor, "age_days": age_days, "horizons": marks, "collected_to_date_minor": total,
            "first_crossing_day": first, "crossing_reversed": reversed_later}


def portfolio(view):
    """The acquisition build owns attribution. This only sets its spend beside signups and payers."""
    a = view.get("acquisition")
    if not a:
        return {"status": "not_supplied"}
    cost_per = lambda n: pence(Fraction(a["spend_minor"], n)) if n else None  # noqa: E731
    return {"status": "portfolio_only", "source": a.get("source"), "spend_minor": a["spend_minor"], "signed": a.get("signed"), "paid": a.get("paid"),
            "media_per_signup_minor": cost_per(a.get("signed")), "media_per_payer_minor": cost_per(a.get("paid")), "ad_linked_share": a.get("ad_linked_share"),
            "client_cac": "withheld: no client is tied to an ad", "payback": payback(a["spend_minor"], a.get("flows"), a.get("age_days", 0))}


def milestones(book, people):
    """For the acquisition build: first kept service payment and any reversal, by confirmed business only."""
    out = {}
    for t, e in sorted(book["paid"].items(), key=lambda kv: (at(kv[1]["occurred_at"]), kv[0])):
        b = people["business_of"].get(e.get("customer"))
        if e["kind"] != "service" or not b or e["signed_minor"] <= 0:
            continue
        back = book["refunded"].get(t, 0)
        r = out.setdefault(b, {"business": b, "first_service_payment": None, "service_collected_minor": 0, "reversed_minor": 0})
        r["service_collected_minor"] += e["signed_minor"]
        r["reversed_minor"] += back
        if r["first_service_payment"] is None and back < e["signed_minor"]:
            r["first_service_payment"] = e["occurred_at"]
    return list(out.values())
