"""One calculation, several readers. Pure: snapshot in, result out."""
from collections import Counter

from . import DEFINITIONS_VERSION, attribution, creative, decision, economics, feedback, funnel, identity, sources


def run(case, cfg, known_before, occurred_before=None):
    view = sources.as_of_view(case, known_before, occurred_before)
    control = view.get("control") or {}
    delivery = sources.reconcile_delivery(view, cfg)
    people = identity.resolve(view)
    rows = attribution.attribute(view, people, cfg)
    cover = attribution.coverage(rows)
    built = funnel.build(view, people, rows, delivery, cfg)
    compared = compare_forms(view, delivery, people)
    result = {
        "scope": view.get("scope") or "all", "definitions_version": DEFINITIONS_VERSION, "currency": view["currency"],
        "mode": "restated" if occurred_before else "as_known", "known_before": view["as_of"], "occurred_before": view["occurred_before"],
        "window": view["window"], "sources": view.get("sources"),
        "delivery": {k: v for k, v in delivery.items() if k != "rows"}, "ads": sources.by_ad(delivery["rows"]),
        "identity": {k: v for k, v in people.items() if k not in ("requests", "business_of")},
        "attribution": {"rows": rows, "coverage": cover, "sensitivity": attribution.sensitivity(view, people, cfg)},
        "funnel": built["counts"], "money": built["money"], "cohorts": built["cohorts"], "speed_to_call": built["speed_to_call"],
        "form_comparison": compared, "undated_evidence": view["undated"], "aggregates": view.get("aggregates"),
        "reach": control.get("reach"), "lead_paths": lead_paths(view, delivery["rows"])}
    bridge = view.get("bridge")
    if bridge:
        result["existing_bridge"] = funnel.bridge_view(view, set(bridge["active_adsets"]), bridge["launched_on"])
    if not ((view.get("sources") or {}).get("requests") or {}).get("complete"):
        # Nobody was looked at, so nobody was counted. Empty is not the same as none.
        result["attribution"]["coverage"] = {k: None for k in cover}
        result["identity"] = {k: None for k in result["identity"]}
    result["diagnostics"] = creative.diagnostics(result["ads"])
    result["decision"] = decision.decide(view, cfg, delivery, people, cover, built, compared)
    book = economics.ledger(view)
    events = feedback.shadow(view, people, book, {s["business"] for s in view.get("subscriptions") or []})
    policies = feedback.compare_policies(view, people, book)
    complete = not {"delivery_incomplete", "requests_incomplete", "outcomes_incomplete", "payments_uncertain", "identity_conflict",
                    "study_state_unknown"} & set(result["decision"]["blockers"])
    result["status"] = "complete" if complete else "partial"
    return result, {"summary": feedback.summary(events), "policies": policies, "rows": events}


def compare_forms(view, delivery, people):
    """Platform leads against stored forms. Uses daily totals when one record per person is not available."""
    daily = (view.get("aggregates") or {}).get("tagged_forms_by_day")
    complete = True
    if daily is None:
        if not view.get("requests"):
            return None
        daily = Counter(sources.uk_day(r["occurred_at"]) for r in people["requests"] if r.get("click_tag") or (r.get("channel") or "") == "meta")
        complete = bool((view["sources"].get("requests") or {}).get("complete"))
    platform, unknown = Counter(), set()
    on_meta, elsewhere = {a["ad"] for a in view.get("ads") or [] if a.get("lead_path") == "meta_instant_form"}, Counter()
    for r in delivery["rows"]:
        n = sources.daily_rule(r["leads"]) if r.get("leads") is not None else r.get("leads_stored")
        platform[r["date"]] += n or 0
        elsewhere[r["date"]] += (n or 0) if r["ad"] in on_meta else 0
        if n is None:
            unknown.add(r["date"])
    days = [d for d in sources.window_days(view) if d < sources.uk_day(view["as_of"])]
    out = sources.form_comparison({d: n for d, n in platform.items() if d not in unknown}, daily, days, complete)
    if sum(elsewhere.values()):
        # A form filled in on Facebook never reaches the website, so it can never match a website form.
        same = sources.form_comparison({d: n - elsewhere[d] for d, n in platform.items() if d not in unknown}, daily, days, complete)
        out["website_only"] = {**{k: v for k, v in same.items() if k != "differences"}, "platform_leads_left_out": sum(elsewhere.values())}
    last = days[-7:]
    known = [platform[d] for d in last if d in platform and d not in unknown]
    out["recent"] = {"days": len(last), "platform": sum(known) if len(known) == len(last) else None, "forms": sum(daily.get(d, 0) for d in last)}
    return out


def lead_paths(view, rows):
    """Leads split by where the form lives. A Meta form and a website form are different products."""
    path = {a["ad"]: a.get("lead_path") for a in view.get("ads") or []}
    if not any(path.values()):
        return None
    out = {}
    for r in rows:
        p = out.setdefault(path.get(r["ad"]) or "unknown", {"spend_minor": 0, "platform_leads": 0})
        p["spend_minor"] += r["spend_minor"]
        n = sources.daily_rule(r["leads"]) if r.get("leads") is not None else r.get("leads_stored")
        p["platform_leads"] = None if n is None or p["platform_leads"] is None else p["platform_leads"] + n
    for p in out.values():
        p["cost_per_platform_lead_minor"] = economics.per(p["spend_minor"], p["platform_leads"])
    return out
