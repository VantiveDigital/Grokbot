"""Recurring value by state. Trials, arrears and one-off money never reach the headline."""
from collections import defaultdict
from datetime import timedelta
from fractions import Fraction

from . import identity
from .money import add_months, allocate, day, pence

PER_MONTH = {"month": Fraction(1), "year": Fraction(1, 12), "week": Fraction(52, 12)}  # a day rate needs an approved convention
GROUP = {"active": "active", "trialing": "trial", "past_due": "past_due", "unpaid": "not_counted", "paused": "not_counted",
         "incomplete": "not_counted", "incomplete_expired": "ended", "canceled": "ended"}


def per_month(item, on):
    """Exact monthly value before tax at the terms in force on a day, or None when it cannot be known."""
    if item.get("unit_minor") is None or item["interval"] not in PER_MONTH:
        return None
    gross = Fraction(item["unit_minor"] * item.get("quantity", 1))
    if not item.get("discount_until") or on < day(item["discount_until"]):
        gross = max(Fraction(0), gross * (10000 - item.get("discount_bps", 0)) / 10000 - item.get("discount_minor", 0))
    return gross * PER_MONTH[item["interval"]] / item.get("interval_count", 1)


def today_of(view):
    """The last UK day inside the view. Cut-offs are exclusive."""
    return day(view["occurred_before"] - timedelta(microseconds=1))


def classify(view, people):
    on, rows = today_of(view), []
    for i in view["contract_items"]:
        if i.get("mode") == "test":
            continue
        group = GROUP[i["state"]]
        stop = i.get("ended_at") or i.get("cancel_at")
        if stop and day(stop) <= on:
            group = "ended"
        if i["class"] != "fixed":
            group = "not_recurring" if group != "ended" else group
        payable = day(i["trial_end"]) if group == "trial" and i.get("trial_end") else on
        value = per_month(i, max(on, payable))
        other = i.get("currency", view["currency"]) != view["currency"]
        key, known = identity.account(people, i["customer"])
        rows.append({"subscription": i["subscription"], "item": i["item"], "customer": i["customer"], "account": key, "matched": known, "group": group,
                     "state": i["state"], "exact": None if other else value, "reason": "other_currency" if other else None if value is not None else "price_rule_needed",
                     "trial_end": i.get("trial_end"), "ends_on": stop if stop and group != "ended" else None, "renews_on": i.get("renews_on"),
                     "price_change_on": i.get("discount_until") if i.get("discount_until") and day(i["discount_until"]) > on else None})
    # Round each group once, then share the pennies, so the lines always add to the total.
    for g in {r["group"] for r in rows}:
        known = {f"{r['subscription']}/{r['item']}": r["exact"] for r in rows if r["group"] == g and r["exact"] is not None}
        total = pence(sum(known.values(), Fraction(0)))
        share = allocate(total, known) if total else {k: 0 for k in known}
        for r in rows:
            if r["group"] == g:
                r["monthly_minor"] = share.get(f"{r['subscription']}/{r['item']}")
    return sorted(rows, key=lambda r: (r["subscription"], r["item"]))


def summary(view, rows, invoices):
    on = today_of(view)
    total = lambda test: sum(r["monthly_minor"] or 0 for r in rows if test(r))  # noqa: E731
    counted = [r for r in rows if r["group"] in ("active", "trial", "past_due")]
    unknown = [r for r in counted if r["monthly_minor"] is None]
    paid, covered, periods = set(), set(), False
    for i in invoices:
        sub, dated = i.get("subscription"), i.get("service_from") and i.get("service_to")
        periods = periods or bool(sub and dated)
        if (not sub or i.get("state") != "paid" or i.get("other_currency") or i.get("offline")
                or (i.get("paid_minor") or 0) <= 0 or i.get("remaining_minor") not in (0, None)
                or i.get("refunded_minor")):
            continue
        if i.get("latest"):
            paid.add(sub)
        if dated and day(i["service_from"]) <= on < day(i["service_to"]):
            covered.add(sub)
    active = lambda r: r["group"] == "active"  # noqa: E731
    out = {"as_of_day": on.isoformat(), "active_minor": None if any(active(r) for r in unknown) else total(active), "active_known_minor": total(active),
           "latest_invoice_paid_minor": total(lambda r: active(r) and r["subscription"] in paid),
           "service_covered_minor": total(lambda r: active(r) and r["subscription"] in covered) if periods else None,
           "trial_minor": total(lambda r: r["group"] == "trial"), "past_due_minor": total(lambda r: r["group"] == "past_due"),
           "stopped_or_unpaid_minor": total(lambda r: r["group"] == "not_counted"), "unmatched_active_minor": total(lambda r: active(r) and not r["matched"]),
           "future_loss_minor": total(lambda r: active(r) and r["ends_on"]),
           "active_accounts": len({r["account"] for r in rows if active(r)}), "active_plans": len({r["subscription"] for r in rows if active(r)}),
           "trial_plans": len({r["subscription"] for r in rows if r["group"] == "trial"}),
           "unpriced": [f"{r['subscription']}/{r['item']}: {r['reason']}" for r in unknown]}
    for group, metric in (("trial", "trial_minor"), ("past_due", "past_due_minor")):
        if any(r["group"] == group for r in unknown):
            out[metric] = None
    out["provider_reference_minor"] = (None if out["active_minor"] is None or out["past_due_minor"] is None
                                       else out["active_minor"] + out["past_due_minor"])
    return out


def by_account(rows):
    out = defaultdict(int)
    for r in rows:
        if r["group"] == "active":
            out[r["account"]] += r["monthly_minor"] or 0
    return dict(out)


def next_renewals(first, until, anchor=None):
    """Monthly dates from `first` up to but excluding `until`, always from the original day of the month."""
    n, out = 0, []
    while True:
        d = add_months(first, n, anchor or first.day)
        if d >= until:
            return out
        out.append(d)
        n += 1
