"""Creative register checks, test cards, sample sizes and stable offer allocation. Drafts only."""
import hashlib
import math
from statistics import NormalDist

PROOF_FIELDS = ("claim", "unit", "baseline", "period", "source", "permission", "permission_evidence")


def proof_status(proof):
    """A result may be reused only when every field is evidenced and permission is written down."""
    missing = [f for f in PROOF_FIELDS if not (proof or {}).get(f)]
    ok = not missing and proof["permission"] == "written"
    return {"usable": ok, "missing": missing if missing else ([] if ok else ["written permission"])}


def diagnostics(ads):
    """Ratios for one ad at a time. They describe delivery, not sales, and never rank an ad."""
    out = {}
    for ad, a in ads.items():
        def share(x, y):
            return None if a.get(x) is None or not a.get(y) else round(a[x] / a[y], 4)
        out[ad] = {"cost_per_thousand_minor": None if not a.get("impressions") else round(a["spend_minor"] * 1000 / a["impressions"]),
                   "clicks_per_impression": share("link_clicks", "impressions"), "landing_per_click": share("landing_views", "link_clicks"),
                   "platform_leads_per_landing": share("leads", "landing_views")}
    return out


def sample_per_arm(base, target, power=0.8, alpha=0.05):
    """Prospects needed in each arm to tell two shares apart (two-sided, normal approximation)."""
    if not (0 < base < 1 and 0 < target < 1) or base == target:
        return None
    z = NormalDist().inv_cdf(1 - alpha / 2) + NormalDist().inv_cdf(power)
    return math.ceil(z * z * (base * (1 - base) + target * (1 - target)) / (target - base) ** 2)


def feasibility(actions, days, test_days, base, target):
    per_arm = sample_per_arm(base, target)
    pace = actions / days
    total = pace * test_days
    return {"actions_expected_in_test": round(total, 1), "needed_per_arm": per_arm,
            "days_needed_for_two_arms": None if per_arm is None or not pace else math.ceil(2 * per_arm / pace),
            "feasible": per_arm is not None and total >= 2 * per_arm}


def allocate(experiment, business_ref, variants):
    """Same business, same variant, for ever. Record eligibility before calling."""
    h = int(hashlib.sha256(f"{experiment}|{business_ref}".encode()).hexdigest(), 16)
    return sorted(variants)[h % len(variants)]


CARDS = [
    {"id": "control", "name": "Control: the verified Ant advert, unchanged", "question": "What does it achieve under the current terms?",
     "hook": "Transcribe the approved opening from the finished video. Do not write it from memory.",
     "evidence": "Ant's approved result with its dates, units and limits.", "scenes": "As filmed.",
     "cta": "As filmed, to the same page.", "risk": "The current ad copy still carries retired guarantee wording. It needs an approved edit first.",
     "effort": "Low", "metric": "Verified fits per £100 of delivery"},
    {"id": "A", "name": "A: opening", "question": "Does a concrete customer problem bring more suitable enquiries?",
     "hook": "Which jobs would you like more of in your area?", "evidence": "Same as control.",
     "scenes": "New opening only, then the control from its second scene.", "cta": "Same as control.",
     "risk": "May bring curiosity rather than intent.", "effort": "Low: one new line on camera", "metric": "Verified fits per £100 of delivery"},
    {"id": "B", "name": "B: proof sequence", "question": "Does showing the verified result earlier hold attention?",
     "hook": "Same words as control.", "evidence": "The same approved result, moved to the second scene.",
     "scenes": "Opening, result on screen, who Ant is, what we do, call to action.", "cta": "Same as control.",
     "risk": "A number before its context can overpromise.", "effort": "Low: re-edit only", "metric": "Landing views per click, then verified fits"},
    {"id": "C", "name": "C: objection", "question": "Does explaining the ongoing service reduce poor-fit enquiries?",
     "hook": "Same words as control.", "evidence": "What is done each month, shown on real screens with private details covered.",
     "scenes": "Control, with one added scene on what happens after the site goes live.", "cta": "Same as control.",
     "risk": "Longer, and may lower the number of enquiries while raising fit.", "effort": "Medium: one new scene", "metric": "Share of enquiries later rated poor"},
]


def experiments_md(case, result):
    from .export import NEEDED
    reg = case.get("creatives") or []
    f = case.get("feasibility") or {}
    out = ["# Test cards (drafts, nothing is live)", "", "Each card changes one thing. Nik decides whether any of them runs.", ""]
    for c in CARDS:
        out += [f"## {c['name']}", "", f"- Question: {c['question']}", f"- Hook: {c['hook']}", f"- Evidence to show: {c['evidence']}",
                f"- Scene order: {c['scenes']}", f"- Call to action: {c['cta']}", f"- Risk: {c['risk']}", f"- Effort: {c['effort']}",
                f"- Measure: {c['metric']}", ""]
    out += ["## First test after Christmas", "", "Control against A. Only the opening changes. Speaker, proof, length, page, offer, audience and call to action stay the same.",
            "Start only when: the Christmas offer has ended, the proof file is complete, every enquiry records its ad, and Nik has set the smallest difference worth acting on.", ""]
    if reg:
        out += ["### Proof file", ""]
        for r in reg:
            p = proof_status(r.get("proof"))
            out.append(f"- {r.get('label') or r['ad']}: " + ("ready" if p["usable"] else "not ready, missing " + ", ".join(p["missing"])))
        if not any(proof_status(r.get("proof"))["usable"] for r in reg):
            out.append("- With no complete proof file, the testimonial test does not run.")
        out.append("")
    if f:
        r = feasibility(**f)
        out += ["### Is there enough traffic?", "",
                f"- At {f['actions']} platform leads in {f['days']} days, a {f['test_days']}-day test would see about {r['actions_expected_in_test']} in total.",
                f"- Telling {f['base']:.0%} from {f['target']:.0%} needs about {r['needed_per_arm']} enquiries in each arm, roughly {r['days_needed_for_two_arms']} days at this pace.",
                f"- Verdict: {'enough' if r['feasible'] else 'not enough. Treat the first fortnight as a tracking check, not a contest'}.", ""]
    out += ["## Setup fee test (scenario only)", "", "- Control: the verified current offer.", "- Variant: £300 setup in two payments of £150.",
            "- Later scenario: £500 setup. Not part of this test.", "- One variant per business, set before any quote. If Nik picks the offer, report it as an observation.",
            "- Main measure: realised 60-day contribution per eligible business, non-buyers included.",
            "- Guardrails: signup rate, time to first payment, 90-day retention, complaints.",
            "- Nik must first confirm: the trigger for the second payment, minimum period, refund terms, smallest worthwhile gain, acceptable loss of signups, end date and stop rule.",
            "- No price, waiver or checkout is changed by this card.", "", "## Decision gates now", ""]
    d = result["decision"]
    out += [f"- {b['blocker'].replace('_', ' ')} ({b['gate']})" for b in d["blockers_in_order"]] or ["- none blocking"]
    out += [f"- needed from Nik or the account: {NEEDED.get(x, x)}" for x in d["missing_inputs"]]
    return "\n".join(out) + "\n"
