"""Choose the next intervention, or a reason to hold (spec sections 12 and 13).

Precedence runs before opportunity: a broken journey or an unverified profile outranks
any visibility idea, and missing measurement suppresses performance conclusions.
One primary per account, at most two alternatives, or "observe".
"""
from datetime import date, timedelta

from .util import short_id

# Lower number wins. Each entry: kind, owner, effort (1 low), reversible.
PRECEDENCE = {
    "delivery_broken": (1, "Operations", 1, True),
    "profile_blocked": (2, "Onboarding", 2, True),
    "measurement_gap": (3, "Operations", 1, True),
    "enquiry_quality": (4, "Client Success", 2, True),
    "web_journey": (5, "Client Success", 2, True),
    "service_fit": (6, "Client Success", 3, True),
    "outer_districts": (7, "Client Success", 3, True),
    "review_gap": (8, "Client Success", 1, True),
}


def _decision(tenant, location_id, schema_version, kind, service_id, action, mechanism, evidence, success_test,
              as_of, cfg, rank, state="proposed"):
    prio, owner, effort, reversible = PRECEDENCE[kind]
    issue_id = f"{tenant}/{location_id}/{kind}/{service_id or 'all'}"
    return {"schema_version": schema_version, "tenant": tenant, "location_id": location_id, "issue_id": issue_id,
            "evidence_refs": evidence, "owner": owner, "action": action, "mechanism": mechanism,
            "due_at": (date.fromisoformat(as_of) + timedelta(days=cfg["review_after_days"])).isoformat(),
            "state": state, "success_test": success_test, "kind": kind, "rank": rank, "service_id": service_id,
            "_order": (prio, effort, 0 if reversible else 1, issue_id)}


def candidates(ctx, cfg):
    """ctx carries already-verified facts. Returns every justified intervention, unordered."""
    t, loc, sv, as_of = ctx["tenant"], ctx["location_id"], ctx["schema_version"], ctx["as_of_date"]
    out = []

    def add(kind, service_id, action, mechanism, evidence, test):
        out.append(_decision(t, loc, sv, kind, service_id, action, mechanism, evidence, test, as_of, cfg, "alternative"))

    for fault in ctx.get("delivery_faults") or []:
        add("delivery_broken", None, f"Fix first: {fault['summary']}. Hold visibility conclusions until it works.",
            "Enquiries cannot arrive through a broken route, whatever the ranking.", [fault["ref"]],
            "A test enquiry reaches the client through the repaired route.")
    prof = ctx.get("profile") or {}
    if prof.get("verified") is False:
        add("profile_blocked", None, "Route the unverified Google profile to Onboarding before any profile or ranking work.",
            "An unverified profile cannot be edited or measured reliably.", [prof.get("ref", "profile")],
            "Profile shows as verified in the API.")
    for gap in ctx.get("measurement_gaps") or []:
        add("measurement_gap", None, f"Repair measurement: {gap['summary']}. No performance alert until fixed.",
            "A trend from incomplete coverage can mislead.", [gap["ref"]], "Next run reaches the coverage rule.")
    enq = ctx.get("enquiries") or {}
    if enq.get("calls_stable") and enq.get("genuine_down"):
        add("enquiry_quality", None, "Sample recent calls for intent, service mismatch and duplicates before changing anything.",
            "Stable calls with fewer genuine jobs points to fit or spam, not visibility.", [enq.get("ref", "enquiries")],
            "Labelled sample explains the drop.")
    if enq.get("visibility_stable") and enq.get("web_leads_down"):
        add("web_journey", None, "Check the mobile journey, tracking, demand and season before blaming visibility.",
            "Fewer website enquiries at stable visibility usually means the page or tracking.", [enq.get("ref", "enquiries")],
            "Form and call tracking verified; like-period demand compared.")
    for w in ctx.get("weak_services") or []:
        add("service_fit", w["service_id"],
            f"Review the profile fit and the {w['service_name']} page against the jobs actually done: accurate scope, "
            "local proof of work, a clear mobile call to action. No new town pages without distinct value.",
            "Relevance: Google matches the profile and site to what the searcher asked for.", w["evidence"],
            f"Exposure for '{w['term']}' rises at the next comparable run; relevant enquiries tracked separately.")
    od = ctx.get("outer_districts")
    if od:
        add("outer_districts", od.get("service_id"),
            f"Check distance and the rival mix in {', '.join(od['areas'][:3])} before proposing any content.",
            "Distance is the factor that cannot be changed; confirm the rivals there first.", od["evidence"],
            "Rival mix and distance documented for the weak districts.")
    ms = ctx.get("milestone") or {}
    if ms.get("kind") == "milestone" and not ctx.get("delivery_faults"):
        add("review_gap", None, f"Set one review milestone: {ms['text']} Use the existing NFC card and LeadConnector "
            "request flow. Ask every genuine customer, never by sentiment, never with an incentive or keyword request.",
            "Review count feeds prominence (Google guidance).", ms.get("evidence") or ["competitors"],
            f"Verified review total reaches {ms['target']}.")
    return out


def choose(ctx, cfg):
    """Primary plus up to two alternatives, after checking work already open or observing."""
    cands = candidates(ctx, cfg)
    busy = {a["issue_id"] for a in ctx.get("open_actions") or [] if a.get("state") in ("proposed", "approved", "applied", "observing")}
    experiments = [e for e in ctx.get("experiments") or [] if e.get("state") == "observing"]
    held = []
    keep = []
    for c in sorted(cands, key=lambda c: c["_order"]):
        if c["issue_id"] in busy:
            held.append({"issue_id": c["issue_id"], "reason": "already open"})
            continue
        clash = next((e for e in experiments if c["kind"] in ("service_fit", "outer_districts")
                      and e.get("service_id") in (c["service_id"], None)), None)
        if clash:
            held.append({"issue_id": c["issue_id"], "reason": f"experiment {clash['id']} still observing"})
            continue
        keep.append(c)
    for c in keep:
        c.pop("_order", None)
    if not keep:
        free = ctx.get("free_gaps") or []
        text = ("Observe. No change to the profile or site is justified yet. Fill the free evidence gaps first: "
                f"{', '.join(free)}." if free else "Observe. No new action is justified by the current evidence.")
        obs = _decision(ctx["tenant"], ctx["location_id"], ctx["schema_version"], "measurement_gap", None,
                        text, "Avoid edits made only to look busy.",
                        ["plan"], "Next scheduled evidence shows a change worth acting on.", ctx["as_of_date"], cfg, "observe",
                        state="held")
        obs.pop("_order", None)
        obs["issue_id"] = f"{ctx['tenant']}/{ctx['location_id']}/observe/all"
        obs["kind"] = "observe"
        return {"primary": obs, "alternatives": [], "held": held}
    keep[0]["rank"] = "primary"
    return {"primary": keep[0], "alternatives": keep[1:3], "held": held}


# ------------------------------------------------------------------ learning

STATES = ("proposed", "approved", "applied", "observing", "reviewed", "reverted")


def experiment(intervention_id, owner, service_id, zone, change, evidence, hypothesis, baseline_ids, outcome_metric,
               applied_on, cfg, confounders=(), rollback=""):
    start = date.fromisoformat(applied_on)
    w = cfg["observation_window_days"]
    return {"id": short_id("exp", [intervention_id, applied_on]), "intervention_id": intervention_id, "owner": owner,
            "service_id": service_id, "zone": zone, "change": change, "evidence": list(evidence), "hypothesis": hypothesis,
            "baseline_ids": list(baseline_ids), "expected_direction": "up", "outcome_metric": outcome_metric,
            "before_window": [(start - timedelta(days=w)).isoformat(), (start - timedelta(days=1)).isoformat()],
            "after_window": [(start + timedelta(days=1)).isoformat(), (start + timedelta(days=w)).isoformat()],
            "confounders": list(confounders), "rollback": rollback, "state": "proposed"}


def verdict(exp, comparison, demand=None, min_jobs=5):
    """comparison: compare.compare() for the outcome series. demand: {before, after} qualified enquiries."""
    conf = [c for c in exp.get("confounders") or [] if c]
    if exp.get("state") not in ("applied", "observing", "reviewed"):
        return "pending", "change not verified as applied; a draft is never evidence"
    if comparison is None or not comparison.get("reliable"):
        return "inconclusive", "no comparable measurement with usable coverage"
    if conf:
        return "inconclusive", f"unresolved confounder(s): {', '.join(conf)}"
    pp = comparison["change_pp"]
    if demand and (demand.get("before", 0) + demand.get("after", 0)) < min_jobs:
        demand_note = "too few jobs to judge demand"
    else:
        demand_note = None
    if pp is not None and pp <= -10 and exp.get("harm_verified"):
        return "adverse", "verified harm; escalate with a restore plan for approval"
    if pp is not None and pp > 0:
        if demand and not demand_note and demand["after"] < demand["before"]:
            return "mixed", "visibility improved but qualified demand moved the other way"
        return "promising", "target metric improved with usable coverage; seek replication" + (f" ({demand_note})" if demand_note else "")
    return "no_observed_improvement", "comparable data, no gain over the agreed window"
