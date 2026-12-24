"""Money movements: one economic entry per transaction, corrections kept beside what they correct."""
from collections import defaultdict

from .money import at, month
from .schemas import INCOME

FINAL = {"settled", "failed", "won", "lost"}
UNSURE = {"event_reused", "transaction_conflict", "refund_without_payment", "refund_exceeds_payment", "other_currency"}


def ledger(view):
    """Replay every delivery in any order and reach the same answer."""
    groups, deliveries, gaps, problems = defaultdict(list), {}, set(), []

    def problem(issue, ref, minor):
        gaps.add(issue)
        problems.append({"issue": issue, "ref": ref, "minor": minor})

    for m in view["movements"]:
        if deliveries.setdefault(m["event"], m) != m:
            problem("event_reused", m["event"], abs(m["signed_minor"]))
        groups[(m["transaction"], m["kind"])].append(m)
    entries, other = {}, defaultdict(int)
    for key, seen in sorted(groups.items()):
        if len({(m["signed_minor"], m.get("currency", view["currency"]), m.get("customer"), m.get("parent")) for m in seen}) > 1:
            problem("transaction_conflict", key[0], max(abs(m["signed_minor"]) for m in seen))
            continue
        # The state with the latest provider time wins, however late or early it was delivered.
        best = max(seen, key=lambda m: (at(m.get("state_at") or m["occurred_at"]), m["state"] in FINAL, at(m["observed_at"]), m["state"], m["event"]))
        e = {**best, "occurred_at": min((m["occurred_at"] for m in seen), key=at), "deliveries": len(seen)}
        if e.get("currency", view["currency"]) != view["currency"]:
            gaps.add("other_currency")
            other[e["currency"]] += e["signed_minor"] if e["state"] in ("settled", "won", "lost") else 0
            continue
        entries[key] = e
    paid = {t: e for (t, k), e in entries.items() if k in INCOME and e["state"] == "settled"}
    refunded = defaultdict(int)
    for (t, k), e in entries.items():
        if k == "refund" and e["state"] == "settled":
            if e.get("parent") in paid:
                refunded[e["parent"]] -= e["signed_minor"]
            else:
                problem("refund_without_payment", t, abs(e["signed_minor"]))
    for t, n in refunded.items():
        if n > paid[t]["signed_minor"]:
            problem("refund_exceeds_payment", t, n - paid[t]["signed_minor"])
    # A payout moves money already counted. A dispute takes the money out while it is open.
    counted = {k: e for k, e in entries.items()
               if k[1] != "payout" and (e["state"] == "settled" or k[1].startswith("dispute") and e["state"] in ("won", "lost", "open"))}
    cash, restated = defaultdict(lambda: defaultdict(int)), defaultdict(int)
    for (_, k), e in counted.items():
        cash[month(e["occurred_at"])][k] += e["signed_minor"]
        if k != "fee":
            restated[month((paid.get(e.get("parent")) or e)["occurred_at"])] += e["signed_minor"]

    def total(*kinds):
        return sum(e["signed_minor"] for (_, k), e in counted.items() if k in kinds)

    return {"gross": {k: total(k) for k in INCOME}, "fees_minor": total("fee"), "refunds_minor": total("refund"),
            "disputes_minor": total("dispute", "dispute_reversal"),
            "net_minor": None if gaps & UNSURE else sum(e["signed_minor"] for e in counted.values()),
            "contested_minor": -sum(e["signed_minor"] for (_, k), e in entries.items() if k == "dispute" and e["state"] == "open"),
            "pending": sum(e["state"] == "pending" for e in entries.values()),
            "repeat_deliveries": sum(e["deliveries"] - 1 for e in entries.values()),
            "cash_by_month": {m: {**dict(sorted(v.items())), "net": sum(v.values())} for m, v in sorted(cash.items())},
            "restated_income_by_month": dict(sorted(restated.items())), "other_currency": dict(other), "gaps": sorted(gaps),
            "problems": problems, "paid": paid, "refunded": dict(refunded), "entries": counted}
