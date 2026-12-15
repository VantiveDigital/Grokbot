"""One recommendation, decided by ordered gates. Nothing here can change a budget, an ad or a price."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from lib.local_seo.util import UK, parse_instant, sha256_of

from . import economics


# (blocker, gate, what to do next)
GATES = [
    ("over_owner_cap", "cap", "Tell Nik now: spend is above the cap they set. Nothing is changed automatically."),
    ("delivery_incomplete", "coverage", "Fix the spend record before reading any result from it."),
    ("requests_incomplete", "coverage", "Get one dated record per enquiry, with a verified contact reference."),
    ("outcomes_incomplete", "coverage", "Get dated fit, signup and payment records for the same people."),
    ("identity_conflict", "coverage", "Check the contacts claimed by two businesses."),
    ("payments_uncertain", "coverage", "Reconcile the unmatched payment or refund."),
    ("signal_health", "coverage", "Meta shows no leads while forms arrived. Check the tracking before judging any ad."),
    ("incomplete_ad_linkage", "coverage", "Record which ad each enquiry came from."),
    ("study_state_unknown", "cap", "Read the split test list successfully. An error is not an empty list."),
    ("frozen_test", "cap", "Leave the running split test alone until its end date."),
    ("immature", "maturity", "Wait for more signups to pass their first payment date."),
    ("unknown_costs", "economics", "Record fees, delivery cost and setup hours so margin can be worked out."),
    ("economics_below_hurdle", "economics", "Review price, fit and delivery cost before spending more."),
    ("no_setup_slots", "capacity", "Clear setup work first. More enquiries could not be served."),
    ("service_failures", "service", "Fix the open client service failures before adding work."),
]
ACTION = {b: a for b, _, a in GATES}
GATE_OF = {b: g for b, g, _ in GATES}


def capacity_slots(capacity):
    if not capacity:
        return None
    if capacity.get("open_slots") is not None:
        return capacity["open_slots"]
    return economics.setup_slots(*(capacity.get(k) for k in ("weekly_hours", "committed_hours", "contingency_hours", "backlog_hours", "hours_per_setup")))


def scenarios(proposal, slots):
    """Low, central and high intake. Labelled as scenarios, never as forecasts with known odds."""
    if not proposal:
        return None
    spend = proposal["spend_minor"]
    shares, costs = proposal["signup_share_range"], proposal["cost_per_prospect_range_minor"]
    low = economics.intake(spend, max(costs), min(shares))
    mid = economics.intake(spend, sum(costs) // len(costs), (float(min(shares)) + float(max(shares))) / 2)
    high = economics.intake(spend, min(costs), max(shares))
    setups = {"low": economics.whole(low[1]), "central": round(float(mid[1]), 1), "high": economics.whole(high[1], up=True)}
    return {"label": "scenario, not a forecast", "spend_minor": spend,
            "prospects": {"low": economics.whole(low[0]), "central": round(float(mid[0]), 1), "high": economics.whole(high[0], up=True)},
            "setups": setups, "open_slots": slots, "fits_capacity": None if slots is None else setups["high"] <= slots}


def decide(case, cfg, delivery, identity, cover, funnel, comparison):
    src, owner = case.get("sources") or {}, case.get("owner_inputs") or {}
    c, m = funnel["counts"], funnel["money"]
    blockers, missing, notes = set(), [], []

    def need(name, blocker):
        if not (src.get(name) or {}).get("complete"):
            blockers.add(blocker)
    need("requests", "requests_incomplete")
    for n in ("stages", "subscriptions", "ledger"):
        need(n, "outcomes_incomplete")
    if delivery["gaps"]:
        blockers.add("delivery_incomplete")
    if identity["conflicts"]:
        blockers.add("identity_conflict")
    if m["ledger_gaps"]:
        blockers.add("payments_uncertain")
    if cover["ad_linked_share"] is None or cover["ad_linked_share"] < float(cfg["min_ad_linked_share"]):
        blockers.add("incomplete_ad_linkage")
    if c["mature_signups"] < cfg["min_mature_signups"]:
        blockers.add("immature")
    if m["contribution_minor"] is None:
        blockers.add("unknown_costs")
    if comparison and comparison["recent"]["forms"] and comparison["recent"]["platform"] == 0:
        blockers.add("signal_health")

    studies = src.get("studies")
    if studies is None:
        missing.append("split_test_list")
    elif not studies.get("complete"):
        blockers.add("study_state_unknown")
    if any(s.get("active") or s.get("frozen") for s in case.get("studies") or []):
        blockers.add("frozen_test")

    cap = owner.get("cap") or {}
    if cap.get("amount_minor") is None:
        missing.append("spend_cap")
    elif cap.get("spent_minor") is None:
        missing.append("spend_in_cap_period")
    elif cap["spent_minor"] > cap["amount_minor"]:
        blockers.add("over_owner_cap")
    for k in ("payback_horizon_days", "contribution_hurdle_minor"):
        if owner.get(k) is None:
            missing.append(k)
    slots = capacity_slots(case.get("capacity"))
    proposal = case.get("proposal")
    if proposal:
        try:
            shares = [Decimal(str(x)) for x in proposal.get("signup_share_range", [])]
            costs = proposal.get("cost_per_prospect_range_minor")
            valid = (shares and all(x.is_finite() and 0 <= x <= 1 for x in shares) and max(shares) > 0
                     and costs and all(type(x) is int and x > 0 for x in costs)
                     and all(type(proposal.get(k)) is int and proposal[k] > 0 for k in ("spend_minor", "expected_prospects"))
                     and all(type(proposal.get(k, 0)) is int and proposal.get(k, 0) >= 0
                             for k in ("committed_minor", "non_paid_prospects")))
        except (InvalidOperation, TypeError):
            valid = False
        if not valid:
            missing.append("valid_prospect_and_spend_scenario")
            proposal = None
        else:
            proposal = dict(proposal, signup_share_range=shares)
    plan = scenarios(proposal, slots)
    if slots is None:
        missing.append("setup_capacity")
    elif slots <= 0 or (plan and plan["fits_capacity"] is False):
        blockers.add("no_setup_slots")
    failures = case.get("critical_service_failures")
    if failures is None:
        missing.append("service_health")
    elif failures:
        blockers.add("service_failures")

    # The per-prospect limit needs the owner's reserve and a mature payment share, or it stays unknown.
    lim = case.get("limit_inputs") or {}
    limit = economics.media_limit(lim.get("pay_share"), lim.get("contribution_per_payer_minor"), lim.get("per_prospect_cost_minor"), lim.get("reserve_minor"))
    if limit is None:
        missing.append("media_limit_inputs")
    elif limit <= 0 or (proposal and proposal["spend_minor"] > limit * proposal["expected_prospects"]):
        blockers.add("economics_below_hurdle")
    hurdle = owner.get("contribution_hurdle_minor")
    if hurdle is not None and m["contribution_minor"] is not None and m["contribution_minor"] < hurdle:
        blockers.add("economics_below_hurdle")

    order = [b for b, _, _ in GATES if b in blockers]
    clear = not order and not missing
    ceiling = None
    if clear:
        options = [cap["amount_minor"] - cap["spent_minor"] - (proposal or {}).get("committed_minor", 0)]
        if proposal:
            options.append(proposal["spend_minor"])
            share, cost = max(proposal["signup_share_range"]), min(proposal["cost_per_prospect_range_minor"])
            options.append(economics.capacity_ceiling(slots, share, cost, proposal.get("non_paid_prospects", 0), proposal.get("committed_minor", 0)))
        ceiling = max(0, min(options))
        clear = bool(proposal) and ceiling > 0
    if case.get("budget_level") == "campaign":
        notes.append("The budget is set on the campaign, so no ad set budget change is suggested.")
    if "over_owner_cap" in blockers:
        notes.append("No automatic step is taken. Existing account protections are untouched.")
    if order:
        action, reason = ACTION[order[0]], order[0]
    elif missing:
        action, reason = "Ask Nik for the missing limits before any number is suggested.", "owner_inputs_missing"
    elif not clear:
        action, reason = "No change is proposed.", "nothing_to_decide"
    else:
        action, reason = "Nik could review a higher budget, up to the ceiling shown. It is a limit, not a target.", "gates_clear"
    as_of = parse_instant(case["as_of"])
    review = (as_of.astimezone(UK).date() + timedelta(days=cfg["evidence_days"]))
    dues = sorted(date.fromisoformat(r["due"]) + timedelta(days=cfg["payment_grace_days"] + 1) for r in funnel["payment_rows"]
                  if r["due"] and r["state"] in ("not_due", "in_grace"))
    later = [d for d in dues if d > as_of.astimezone(UK).date()]
    if later and order and order[0] == "immature":
        review = later[0]
    return {"decision": "review_increase" if clear else "hold", "urgent": "over_owner_cap" in blockers,
            "blockers": sorted(blockers), "blockers_in_order": [{"blocker": b, "gate": GATE_OF[b]} for b in order],
            "missing_inputs": sorted(missing), "first_reason": reason, "action": action, "ceiling_minor": ceiling,
            "media_limit_per_prospect_minor": limit, "scenario": plan, "open_slots": slots, "notes": notes,
            "ad_winner": None, "ad_winner_note": winner_note(blockers), "next_review": review.isoformat(),
            "expires": "on new evidence, or at the next review date"}


def winner_note(blockers):
    """Ads are never ranked here. Say why, so a reader does not go looking for a winner in the spend table."""
    if "incomplete_ad_linkage" in blockers or "requests_incomplete" in blockers:
        return "withheld: too few enquiries can be tied to an ad"
    if "immature" in blockers:
        return "withheld: too few signups are old enough to judge"
    return "withheld: needs a planned comparison, not a ranking of past ads"


def ops_items(result):
    """Input for `wake.py ops`. The fingerprint changes only when the decision materially changes."""
    d = result["decision"]
    if d["first_reason"] == "nothing_to_decide":
        return {"items": []}
    scope = result["scope"]
    items = [{"ref": f"acquisition/{scope}/decision", "priority": "urgent" if d["urgent"] else "review",
              "fingerprint": sha256_of([d["decision"], d["blockers"], d["missing_inputs"], d["ceiling_minor"]])[:16]}]
    return {"items": items}
