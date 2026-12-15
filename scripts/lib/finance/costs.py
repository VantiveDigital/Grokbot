"""One cost, several pieces of evidence. Likely duplicates are flagged for a person, not silently removed."""
from collections import defaultdict

from . import identity
from .money import allocate, day, month


def month_of(c):
    return c.get("service_month") or month(c["paid_on"])


def review(view, cfg, only=None):
    """Totals for one month (YYYY-MM) or everything. `recorded` is what the books say today."""
    rows = [c for c in view["costs"] if only is None or month_of(c) == only]
    controls, rows = [c for c in rows if c["evidence"] == "control"], [c for c in rows if c["evidence"] != "control"]
    unknown = [c["ref"] for c in rows if c.get("minor") is None]
    foreign = [c["ref"] for c in rows if c.get("currency", view["currency"]) != view["currency"]]
    usable = sorted((c for c in rows if c["ref"] not in unknown + foreign), key=lambda c: (day(c["paid_on"]), c["ref"]))
    same_receipt, confirmed, conflicts, gone = defaultdict(list), [], [], set()
    for c in usable:
        if c.get("receipt"):
            same_receipt[(c["supplier"], c["receipt"])].append(c)
    for first, *rest in same_receipt.values():
        for extra in rest:
            if extra["minor"] == first["minor"]:
                confirmed.append((first["ref"], extra["ref"], extra["minor"]))
                gone.add(extra["ref"])
            else:
                conflicts.append((first["ref"], extra["ref"], extra["minor"] - first["minor"]))
    # Same supplier, amount and day, but only one of the two names its receipt: probably one cost seen twice.
    named = [c for c in usable if c.get("receipt") and c["ref"] not in gone]
    loose = [c for c in usable if not c.get("receipt") and c["evidence"] not in ("usage", "template")]
    pairs, taken = [], set()
    options = sorted((abs((day(a["paid_on"]) - day(b["paid_on"])).days), day(a["paid_on"]).isoformat(), a["ref"], b["ref"], b["minor"]) for a in named for b in loose
                     if a["supplier"] == b["supplier"] and a["minor"] == b["minor"] and abs((day(a["paid_on"]) - day(b["paid_on"])).days) <= cfg["duplicate_window_days"])
    for _, when, a, b, minor in options:
        if not taken & {a, b}:
            taken |= {a, b}
            pairs.append({"first": a, "second": b, "minor": minor, "day": when})
    recorded, sure, maybe = sum(c["minor"] for c in usable), sum(p[2] for p in confirmed), sum(p["minor"] for p in pairs)
    families, booked = defaultdict(int), defaultdict(int)
    for c in usable:
        if c["ref"] not in gone:
            families[c["family"]] += c["minor"]
            booked[(c["supplier"], month_of(c))] += c["minor"]
    checks = []
    for s in sorted({c["supplier"] for c in controls}):
        control = sum(c["minor"] for c in controls if c["supplier"] == s)
        covered = {month_of(c) for c in controls if c["supplier"] == s}  # compare only the months the control speaks for
        have = sum(v for (who, m), v in booked.items() if who == s and m in covered)
        checks.append({"supplier": s, "months": sorted(covered), "booked_minor": have, "control_minor": control, "difference_minor": control - have})
    return {"period": only or "all", "rows": len(usable), "recorded_minor": recorded, "confirmed_duplicate_minor": sure, "possible_duplicate_minor": maybe,
            "range_minor": [recorded - sure - maybe, recorded - sure], "prepaid_usage_minor": sum(c["minor"] for c in usable if c["evidence"] == "usage"),
            "converted_at_fixed_rate_minor": sum(c["minor"] for c in usable if c.get("estimated")), "by_family": dict(sorted(families.items())),
            "duplicates": confirmed, "conflicting_receipts": conflicts, "pairs_to_check": sorted(pairs, key=lambda p: (p["day"], p["first"])),
            "unknown_amounts": unknown, "other_currency": foreign, "controls": checks, "complete": not unknown and not foreign and not conflicts, "removed": sorted(gone)}


FIELD = {"service": "service_minor", "setup": "setup_minor", "job_fee": "job_fees_minor", "refund": "refunds_minor", "dispute": "refunds_minor",
         "dispute_reversal": "refunds_minor", "fee": "fees_minor"}


def clients(view, people, book, cfg, only, missing, hourly_minor=None):
    """What each account contributed in one month. Income without a confirmed owner keeps its own line."""
    seen = review(view, cfg, only)
    accounts = defaultdict(lambda: {"service_minor": 0, "setup_minor": 0, "job_fees_minor": 0, "other_income_minor": 0, "refunds_minor": 0, "fees_minor": 0,
                                    "delivery_minor": 0, "confirmed": True})
    loose = 0
    for (_, k), e in book["entries"].items():
        if month(e["occurred_at"]) != only:
            continue
        customer = e.get("customer") or (book["paid"].get(e.get("parent")) or {}).get("customer")
        if not customer:
            loose += e["signed_minor"]
            continue
        key, sure = identity.account(people, customer)
        accounts[key][FIELD.get(k, "other_income_minor")] += e["signed_minor"]
        accounts[key]["confirmed"] = sure
    skip, shared = {*seen["removed"], *seen["unknown_amounts"], *seen["other_currency"]}, 0
    for c in view["costs"]:
        if c["evidence"] == "control" or c["ref"] in skip or month_of(c) != only:
            continue
        if c["family"] == "delivery" and c.get("business"):
            accounts[c["business"]]["delivery_minor"] -= c["minor"]
        elif c["family"] in ("shared", "delivery"):
            shared += c["minor"]
    earning = {k: 1 for k, a in accounts.items() if a["service_minor"] > 0}
    split = allocate(shared, earning) if earning and shared else {}
    minutes = {t["business"]: t["minutes"] for t in view.get("owner_time") or [] if t["month"] == only}
    out = []
    for k, a in sorted(accounts.items()):
        # Setup money is one-off, so it stays on its own line and out of the monthly contribution.
        direct = sum(a[f] for f in ("service_minor", "job_fees_minor", "other_income_minor", "refunds_minor", "fees_minor", "delivery_minor"))
        time = None if hourly_minor is None or k not in minutes else minutes[k] * hourly_minor // 60
        out.append({"account": k, **a, "direct_known_minor": direct, "shared_share_minor": split.get(k), "after_shared_minor": direct - split[k] if k in split else None,
                    "after_owner_time_minor": None if time is None else direct - time,
                    "margin_claim": "supported" if a["confirmed"] and not missing else "withheld"})
    return {"month": only, "accounts": out, "missing": sorted(missing), "income_without_customer_minor": loose, "shared_pool_minor": shared,
            "shared_rule": "equal share per account with service income. Dropping one client would not save its share.", "owner_rate_minor": hourly_minor,
            "biggest_cost_family": max(seen["by_family"].items(), key=lambda kv: (kv[1], kv[0]), default=None),
            "acquisition_minor": seen["by_family"].get("acquisition", 0), "unmatched_cost_minor": seen["by_family"].get("unmatched", 0)}
