"""One calculation, several readers. Pure: snapshot in, result out."""
from lib.local_seo.util import iso, sha256_of

from . import DEFINITIONS_VERSION, adapters, cohorts, costs, events, forecast, identity, reconcile, recurring
from .money import day, days

SECTIONS = {"billing": ("register", "subscriptions"), "collections": ("invoices", "payments", "fees"), "processor": ("processor",), "bank": ("bank",),
            "costs": ("costs",), "forecast": ("subscriptions", "invoices", "bank", "plan")}


def run(case, cfg, known_before, occurred_before=None, previous=None):
    view = adapters.view(case, known_before, occurred_before)
    people = identity.resolve(view)
    book = events.ledger(view)
    bills = reconcile.invoices(view, book)
    rows = recurring.classify(view, people)
    figures = recurring.summary(view, rows, bills["rows"])
    price = (view.get("owner") or {}).get("plan_price_minor") or cfg["plan_price_minor"]
    cash = forecast.cash(view, rows, bills, book, cfg, previous)
    months = view.get("cost_months") or []
    missing = adapters.gaps(view, "payments", "fees", "costs", "time")
    owner = view.get("owner") or {}
    result = {
        "definitions_version": DEFINITIONS_VERSION, "currency": view["currency"], "mode": "restated" if occurred_before else "as_known",
        "known_before": iso(view["known_before"]), "occurred_before": iso(view["occurred_before"]), "notes": view.get("notes") or [],
        "sections": {s: {"status": "complete" if not adapters.gaps(view, *names) else "partial", "gaps": adapters.gaps(view, *names)} for s, names in SECTIONS.items()},
        "recurring": figures, "plans": [{k: v for k, v in r.items() if k != "exact"} for r in rows], "bridge": reconcile.billing_bridge(view, rows),
        "invoices": {k: v for k, v in bills.items() if k != "rows"}, "ledger": {k: v for k, v in book.items() if k not in ("paid", "refunded", "entries")},
        "processor": reconcile.processor(view), "payouts": reconcile.payouts(view, not adapters.gaps(view, "bank")),
        "costs": {"all": costs.review(view, cfg), "months": {m: costs.review(view, cfg, m) for m in months}},
        "clients": {m: costs.clients(view, people, book, cfg, m, missing, owner.get("hourly_minor")) for m in months},
        "retention": cohorts.retention(view), "acquisition": cohorts.portfolio(view), "milestones": cohorts.milestones(book, people),
        "cash": cash, "thresholds": forecast.plans_needed(figures["active_known_minor"], price, cfg["targets_minor"]),
        "growth": forecast.growth(view, rows, {**cfg, "plan_price_minor": price}, {"no_new_sales": {}, **(view.get("scenarios") or {})}),
        "reinvestment": forecast.reinvest(cash, owner, cfg)}
    result["exceptions"] = exceptions(view, rows, people, book, bills, result["costs"]["all"])
    result["actions"] = actions(result, rows, bills, cfg)
    result["status"] = "complete" if result["sections"]["billing"]["status"] == "complete" else "partial"
    return result


def exceptions(view, rows, people, book, bills, cost):
    out = []

    def add(key, issue, minor, evidence, candidates=(), check=""):
        out.append({"key": key, "issue": issue, "value_minor": minor, "evidence": evidence, "candidates": sorted(candidates), "proposed_check": check})

    worth = {}
    for r in rows:
        if not r["matched"] and r["group"] in ("active", "trial", "past_due"):
            w = worth.setdefault((r["customer"], r["group"]), [0])
            w[0] += r["monthly_minor"] or 0
    for (customer, group), (minor,) in sorted(worth.items()):
        clues = people["clues"].get(customer, [])
        both = customer in people["ambiguous"]
        add(customer, f"{group}_plan_{'claimed_by_two_businesses' if both else 'not_matched'}", minor, "verified ids conflict" if both else ", ".join(sorted({c["basis"] for c in clues})) or "none",
            people["claims"].get(customer, []) if both else {c["business"] for c in clues}, "Open the Stripe customer and confirm which client it is. Do not match on name or phone alone.")
    for r in view["register"]:
        if r.get("status") == "active" and not r.get("billing_state"):
            add(r["client"], "active_client_without_billing", None, "register", (), "Confirm how this client pays, or whether they are still in setup.")
    for p in book["problems"] + bills["problems"]:
        add(p["ref"], p["issue"], p["minor"], "ledger", (), "Compare with the Stripe record. Leave the difference visible until explained.")
    for p in cost["pairs_to_check"]:
        add(p["second"], "cost_may_be_booked_twice", p["minor"], "same supplier, amount and day; one has a receipt number", [p["first"]], "Check the card or bank line before removing either.")
    return out


def actions(result, rows, bills, cfg):
    """Ordered, one line each. The first is the headline. Nothing here contacts anyone or moves money."""
    on, out = day(result["recurring"]["as_of_day"]), []

    def add(kind, ref, priority, minor, deadline, text):
        out.append({"ref": f"finance/{kind}/{ref}", "kind": kind, "priority": priority, "value_minor": minor, "deadline": deadline, "text": text,
                    "fingerprint": sha256_of([kind, ref, minor, deadline])[:16]})

    for s in ("billing",):
        for n, why in result["sections"][s]["gaps"].items():
            add("source", n, "urgent", None, None, f"Billing figures are incomplete: {n.replace('_', ' ')} ({why.replace('_', ' ')}).")
    for x in result["exceptions"]:
        if x["issue"] in ("transaction_conflict", "event_reused", "refund_without_payment", "refund_exceeds_payment", "payment_over_allocated", "invoice_balance_differs", "allocation_without_payment"):
            add("imbalance", x["key"], "urgent", x["value_minor"], None, f"Explain a ledger difference: {x['issue'].replace('_', ' ')}.")
    renewals = {}
    for r in rows:
        if r["group"] == "active" and r["renews_on"]:
            renewals[r["customer"]] = min(renewals.get(r["customer"], r["renews_on"]), r["renews_on"])
    for x in result["exceptions"]:
        if x["issue"].startswith("active_plan_"):
            add("unmatched", x["key"], "review", x["value_minor"], renewals.get(x["key"]), "Match one active plan that Groundwork does not show.")
    trials = [r for r in rows if r["group"] == "trial" and r["trial_end"]]
    for r in trials:
        if day(r["trial_end"]) <= on:
            add("trial_due", r["subscription"], "urgent", r["monthly_minor"], r["trial_end"], "A trial has passed its first payment date. Check the invoice, any agreed extension and recent notes.")
    for i in bills["rows"]:
        if i["state"] in ("open", "uncollectible") and i["remaining_minor"]:
            add("open_invoice", i["invoice"], "review", i["remaining_minor"], i.get("due"), "An invoice is unpaid. Check for a bank transfer and recent notes first. Nik decides any follow-up.")
    for name in ("evidenced",):
        b = result["cash"]["cases"][name]["first_breach"]
        if b:
            add("reserve", name, "urgent", b["short_minor"], b["day"], "The forecast drops below the reserve.")
    for r in trials:
        if on < day(r["trial_end"]) <= on + days(cfg["trial_notice_days"]):
            add("trial_soon", r["subscription"], "review", r["monthly_minor"], r["trial_end"], "A trial reaches its first payment date. It is not income until it is collected.")
    for r in rows:
        if r["group"] == "active" and r["ends_on"]:
            add("ending", r["subscription"], "review", r["monthly_minor"], r["ends_on"], "An active plan is set to end.")
    for x in result["exceptions"]:
        if x["issue"] == "trial_plan_not_matched":
            add("unmatched_trial", x["key"], "review", x["value_minor"], None, "Match one trial that Groundwork does not show.")
    pairs = result["costs"]["all"]["pairs_to_check"]
    if pairs:
        add("costs", "possible_duplicates", "review", sum(p["minor"] for p in pairs), None, f"{len(pairs)} costs may be booked twice.")
    return out


def ops_items(result):
    """Input for `wake.py ops`. The same state gives the same items, so nothing repeats and a solved issue drops out."""
    return {"items": [{"ref": a["ref"], "priority": a["priority"], "fingerprint": a["fingerprint"]} for a in result["actions"]]}


def replay(inputs, cfg, case):
    """The companion fixture. Each case is independent and goes through the same functions the live path uses."""
    result = run(case, cfg, case["default_as_of"])
    r, b = result["recurring"], result["bridge"]
    out = {"billing": {"legacy": b["legacy_minor"], "active": r["active_minor"], "trial": r["trial_minor"], "unmatched_active": r["unmatched_active_minor"],
                       "latest_open": result["invoices"]["latest_open_minor"], "paid_active_latest": r["latest_invoice_paid_minor"]}}
    x = inputs["ledger"]
    moves = [{"event": e["event"], "transaction": e["transaction"], "kind": e["kind"], "signed_minor": e["signed_minor"], "state": "settled", "occurred_at": e["occurred"],
              "observed_at": e["observed"], **({"parent": e["parent"]} if e.get("parent") else {})} for e in x["events"]]
    books = [events.ledger(adapters.view({"currency": "GBP", "movements": moves}, cut, x["through_exclusive"])) for cut in x["observed_before_exclusive"]]
    out["ledger"] = {"gross_service": books[-1]["gross"]["service"], "setup": books[-1]["gross"]["setup"], "net_after_fees_by_cutoff": [k["net_minor"] for k in books]}
    m = cohorts.movement(inputs["retention"]["opening"], inputs["retention"]["closing"])
    out["retention"] = {"opening": m["opening_minor"], "closing": m["closing_minor"], "gross_bps": m["gross_bps"], "net_bps": m["net_bps"], "lost": m["lost_count"],
                        "opening_count": m["opening_count"]}
    bank = inputs["bank"]
    out["bank"] = forecast.stepped(bank["opening"], bank["reserve"], bank["ordered_movements"])
    g = forecast.plans_needed(inputs["growth"]["active"], inputs["growth"]["price"], inputs["growth"]["targets"])
    out["growth"] = {"plans": [t["plans"] for t in g], "ending": [t["ending_minor"] for t in g]}
    n = inputs["november"]
    seen = "2026-12-15"
    rows = [{"ref": f"c{i}", "supplier": "Meta" if i == 0 else f"s{i}", "evidence": "platform", "family": "shared", "minor": v, "paid_on": "2026-11-30", "observed_at": seen}
            for i, v in enumerate(n["costs"])] + [{"ref": "control", "supplier": "Meta", "evidence": "control", "family": "acquisition", "minor": n["control_meta"], "paid_on": "2026-11-30",
                                                  "observed_at": seen}]
    c = costs.review({"currency": "GBP", "costs": rows}, cfg, "2026-11")
    out["november"] = {"costs": c["recorded_minor"], "gap": n["revenue"] - c["recorded_minor"]}
    p = inputs["processor"]
    balance = [{"balance_ref": k, "type": k, "net_minor": v, "occurred_at": "2027-01-02", "observed_at": "2027-01-02"} for k, v in
               (("service", p["service"]), ("fee", -p["fee"]), ("payout", -p["payout"]))]
    out["processor"] = {"closing": reconcile.processor({"currency": "GBP", "balance": balance, "processor": {"from": "2027-01-01", "to": "2027-02-01",
                                                                                                            "opening_minor": p["opening"]}})["computed_closing_minor"]}
    return out, result
