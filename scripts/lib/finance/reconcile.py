"""Bridges and controls. A difference is always shown with an amount. Nothing is forced to balance."""
from collections import defaultdict

from lib.local_seo.util import EngineError

from .money import at, day


def legacy_counts(r):
    """Groundwork getMrr(): trials count as paying."""
    return r.get("status") not in ("churned", "prospect") and r.get("billing_state") in ("active", "trialing") and bool(r.get("monthly_minor"))


def billing_bridge(view, rows):
    """From the register's monthly figure to the active plan value, one reason per step."""
    cached = [r for r in view["register"] if legacy_counts(r)]
    now, trial_now = defaultdict(int), defaultdict(int)
    for r in rows:
        if r["group"] == "active" and r["monthly_minor"]:
            now[r["subscription"]] += r["monthly_minor"]
        elif r["group"] == "trial" and r["monthly_minor"]:
            trial_now[r["subscription"]] += r["monthly_minor"]
    trials = [r for r in cached if r["billing_state"] == "trialing"]
    held = [r for r in cached if r["billing_state"] == "active"]
    was_active, was_trial = defaultdict(int), defaultdict(int)
    for group, out in ((held, was_active), (trials, was_trial)):
        for r in group:
            out[r.get("subscription") or f"register:{r['client']}"] += r["monthly_minor"]
    start, trial_total = sum(r["monthly_minor"] for r in cached), sum(was_trial.values())
    steps = [("Register: active and trialling", start), ("Take out cached trials", -trial_total),
             ("Cached active, not active in Stripe", -sum(v for s, v in was_active.items() if s not in now)),
             ("Price changed since the register synced", sum(now[s] - v for s, v in was_active.items() if s in now)),
             ("Cached as trial, now active", sum(v for s, v in now.items() if s in was_trial)),
             ("Active plan missing from the register", sum(v for s, v in now.items() if s not in was_active and s not in was_trial))]
    pool = [("Register: trialling", trial_total), ("No longer in trial", -sum(v for s, v in was_trial.items() if s not in trial_now)),
            ("Trial price changed", sum(trial_now[s] - v for s, v in was_trial.items() if s in trial_now)),
            ("Trial missing from the register", sum(v for s, v in trial_now.items() if s not in was_trial))]
    running, out = 0, []
    for label, v in steps:
        running += v
        if v or label.startswith("Register:"):
            out.append({"step": label, "change_minor": v, "running_minor": running})
    active, trial = sum(now.values()), sum(trial_now.values())
    if running != active or sum(v for _, v in pool) != trial:
        raise EngineError("the billing bridge does not add up")  # an arithmetic fault, never a data gap
    return {"legacy_minor": start, "active_minor": active, "difference_minor": start - active, "steps": out,
            "trial_pool": {"steps": [{"step": s, "change_minor": v} for s, v in pool if v], "trial_minor": trial},
            "note": "A change of definition and coverage. Not churn, not a loss and not a cash correction."}


def invoices(view, book):
    """What is owed, from each invoice's own receipts. A paid mark or a promise is not cash."""
    receipts, returned, used, out, problems = defaultdict(int), defaultdict(int), defaultdict(int), [], []
    for a in view["allocations"]:
        used[a["payment"]] += a["minor"]
        if a["payment"] not in book["paid"]:
            problems.append({"issue": "allocation_without_payment", "ref": a["payment"], "minor": a["minor"]})
            continue
        receipts[a["invoice"]] += a["minor"]
        # Which line a partial refund belongs to is unknown, so it counts against every invoice that payment touched.
        returned[a["invoice"]] += min(a["minor"], book["refunded"].get(a["payment"], 0))
    for p, n in used.items():
        if p in book["paid"] and n > book["paid"][p]["signed_minor"]:
            problems.append({"issue": "payment_over_allocated", "ref": p, "minor": n - book["paid"][p]["signed_minor"]})
    for i in view["invoices"]:
        ref, other, due, paid = i["invoice"], i.get("currency", view["currency"]) != view["currency"], i.get("remaining_minor"), i.get("paid_minor")
        if ref in receipts and i.get("total_minor") is not None and not i.get("offline"):
            computed = i["total_minor"] - i.get("credit_minor", 0) - receipts[ref]
            if due is not None and computed != due:
                problems.append({"issue": "invoice_balance_differs", "ref": ref, "minor": computed - due})
            due = computed if due is None else due
        if i.get("offline"):
            cash = 0
            if paid:
                problems.append({"issue": "marked_paid_outside_stripe", "ref": ref, "minor": paid})
        else:
            cash = receipts.get(ref) if paid is None else paid
            cash = None if cash is None else max(0, cash - returned[ref])
        out.append({**i, "remaining_minor": None if other else due, "paid_minor": cash,
                    "refunded_minor": returned[ref], "other_currency": other})
    owed = [i for i in out if i["state"] in ("open", "uncollectible") and i["remaining_minor"] != 0]
    spare = {p: e["signed_minor"] - used[p] for p, e in sorted(book["paid"].items()) if used[p] < e["signed_minor"]}
    def outstanding(rows):
        return None if any(i["remaining_minor"] is None for i in rows) else sum(i["remaining_minor"] for i in rows)
    return {"rows": out, "latest_open_minor": outstanding([i for i in owed if i.get("latest")]),
            "open_minor": outstanding(owed), "open_count": len(owed), "open_unknown": sum(i["remaining_minor"] is None for i in owed),
            "problems": problems, "unallocated_minor": spare if view["allocations"] else None}


def processor(view):
    """Opening balance plus each balance movement once, against the closing balance, in one currency."""
    p = view.get("processor")
    if not p:
        return {"status": "not_supplied"}
    net, other = 0, defaultdict(int)
    for b in view["balance"]:  # already one row per balance_ref
        if not at(p["from"]) <= at(b["occurred_at"]) < at(p["to"]):
            continue
        if b.get("currency", view["currency"]) == view["currency"]:
            net += b["net_minor"]
        else:
            other[b["currency"]] += b["net_minor"]
    closing, stated = p["opening_minor"] + net, p.get("closing_minor")
    gap = None if stated is None else stated - closing
    return {"status": "no_closing_balance" if gap is None else "balanced" if gap == 0 else "unexplained_difference", "opening_minor": p["opening_minor"],
            "movement_minor": net, "computed_closing_minor": closing, "stated_closing_minor": stated, "difference_minor": gap, "other_currency": dict(other)}


def payouts(view, bank_complete):
    """A payout and its bank arrival are two ends of one transfer. Neither is income."""
    by_ref, out = {b["payout"]: b for b in view["bank"] if b.get("payout")}, []
    for p in view["payouts"]:
        hit, near = by_ref.get(p["payout"]), []
        if hit:
            same = hit["minor"] == p["minor"] and hit.get("currency", view["currency"]) == p.get("currency", view["currency"])
            state = "matched" if same else "amount_differs"
        elif p["state"] in ("failed", "canceled"):
            state = "returned_to_stripe"
        else:
            state = "in_transit" if p["state"] != "paid" else "missing_from_bank" if bank_complete else "bank_not_checked"
            near = [b["bank_ref"] for b in view["bank"] if not b.get("payout") and b["minor"] == p["minor"] and p.get("arrives")
                    and abs((day(b["occurred_at"]) - day(p["arrives"])).days) <= 5]
        out.append({"payout": p["payout"], "minor": p["minor"], "arrives": p.get("arrives"), "state": state, "possible_bank_rows": near})
    return out
