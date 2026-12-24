"""Shadow comparison of the events already sent to Meta with the evidence behind them. Sends nothing."""
from collections import Counter

from lib.local_seo.util import parse_instant, sha256_of

from .identity import unit

OLD = {"LeadContacted": "contacted", "LeadQualified": "qualified", "Purchase": "first_service_payment"}


def event_id(tenant, ref, milestone, fact):
    """Same business fact, same id. Two different payments get two ids."""
    return sha256_of({"t": tenant, "r": ref, "m": milestone, "f": fact})[:32]


def batch_state(sent, received, error=False):
    """What can be said about each event in a batch from the platform's single count."""
    if error:
        return "rejected"
    if received is None:
        return "uncertain"
    return "acknowledged" if received == sent else "uncertain"


def _first(stages, *names):
    rows = [s for s in stages if s["stage"] in names]
    dated = [s for s in rows if s.get("occurred_at")]
    return (min(dated, key=lambda s: parse_instant(s["occurred_at"])) if dated else rows[0]) if rows else None


def _before(a, b):
    return bool(a and a.get("occurred_at") and parse_instant(a["occurred_at"]) <= b)


def milestones(stages, payments, policy):
    """Candidate milestones that have their own evidence. Nothing is filled in from a later stage."""
    out = {}
    talk = _first(stages, "conversation")
    if talk:
        out["contacted"] = (talk.get("occurred_at"), "two_way_conversation")
    good, poor = _first(stages, "fit_good"), _first(stages, "fit_poor")
    if good:
        out["qualified"] = (good.get("occurred_at"), "fit_confirmed")
    elif policy == "existing" and not poor:
        booked = _first(stages, "booked")
        if booked:
            out["qualified"] = (booked.get("occurred_at"), "booking")
    kept = [p for p in payments if not p["reversed"]]
    if kept:
        out["first_service_payment"] = (kept[0]["at"], "settled_service_payment")
    return out


def shadow(case, identity, book, signed):
    stages, sent = {}, {}
    for s in case.get("stages") or []:
        stages.setdefault(("business", s["business"]) if s.get("business") else unit(identity, s["contact"]), []).append(s)
    for e in case.get("platform_events") or []:
        sent.setdefault(unit(identity, e["contact"]), []).append(e)
    tenant = case.get("location") or "vantive"
    src = case.get("sources") or {}
    stage_src = src.get("stages") or {}
    looked = lambda n: bool(stage_src.get("complete")) and n in (stage_src.get("covers") or [n])  # noqa: E731
    ledger_known = bool((src.get("ledger") or {}).get("complete"))
    rows = []
    for key in sorted(set(stages) | set(sent) | {("business", b) for b in book["service_payments"] if b}):
        st, pays = stages.get(key, []), book["service_payments"].get(key[1], [])
        cand = milestones(st, pays, "strict")
        poor = _first(st, "fit_poor")
        seen = set()
        for e in sorted(sent.get(key, []), key=lambda e: e["sent_at"]):
            name, at = OLD.get(e["event"]), parse_instant(e["sent_at"])
            if not name:
                continue
            if name in seen:
                category, reason = "duplicate", "already recorded for this business"
            elif name == "qualified":
                booked = _first(st, "booked")
                if poor and not poor.get("occurred_at"):
                    category, reason = "timing_unknown", "rated poor, but the rating has no date"
                elif poor and parse_instant(poor["occurred_at"]) <= at:
                    category, reason = "preventable_mismatch", "already rated poor when this was sent"
                elif poor:
                    category, reason = "later_evidence", "rated poor after this was sent; not knowable at the time"
                elif name in cand:
                    category, reason = "supported", "fit confirmed"
                elif booked:
                    category, reason = "booking_only", "a booking shows an appointment, not fit"
                else:
                    category, reason = ("no_evidence", "no fit evidence on file") if looked("booked") and looked("fit_good") else ("not_checked", "bookings or ratings are not in this snapshot")
            elif name == "first_service_payment":
                if name in cand and _before({"occurred_at": cand[name][0]}, at):
                    category, reason = "supported", "a service payment had settled"
                elif name in cand:
                    category, reason = "sent_before_payment", "sent at signup, the payment came later"
                elif not ledger_known:
                    category, reason = "not_checked", "payment records are not in this snapshot"
                elif key[1] in signed:
                    category, reason = "signup_not_payment", "signed, with no settled service payment"
                else:
                    category, reason = "no_evidence", "no signup or payment on file"
            else:
                category, reason = ("supported", "two-way conversation on file") if name in cand else ("no_evidence", "no conversation on file") if looked("conversation") else ("not_checked", "conversations are not in this snapshot")
            seen.add(name)
            rows.append({"ref": key[1], "old_event": e["event"], "sent_at": e["sent_at"],
                         "proposed_milestone": name if name in cand else ("signup" if category == "signup_not_payment" else None),
                         "evidence_time": cand.get(name, (None,))[0], "category": category, "reason": reason,
                         "event_id": event_id(tenant, key[1], name, cand[name][0]) if name in cand else None})
        for name in sorted(set(cand) - seen):
            rows.append({"ref": key[1], "old_event": None, "sent_at": None, "proposed_milestone": name, "evidence_time": cand[name][0],
                         "category": "not_sent", "reason": cand[name][1], "event_id": event_id(tenant, key[1], name, cand[name][0])})
    return rows


def compare_policies(case, identity, book):
    """Existing rule (a booking counts) against the stricter one (fit must be confirmed)."""
    stages = {}
    for s in case.get("stages") or []:
        stages.setdefault(("business", s["business"]) if s.get("business") else unit(identity, s["contact"]), []).append(s)
    people = {unit(identity, r["contact"]): r["occurred_at"] for r in reversed(identity["requests"]) if r.get("contact")}
    out = {}
    for policy in ("existing", "strict"):
        hits, poor, paid, delays = 0, 0, 0, []
        for key, asked in people.items():
            st = stages.get(key, [])
            # Judge the rule on what was known when it fired, so a later poor rating still counts against it.
            m = milestones([s for s in st if s["stage"] != "fit_poor"], [], policy).get("qualified")
            if not m:
                continue
            bad = _first(st, "fit_poor")
            if bad and bad.get("occurred_at") and m[0] and parse_instant(bad["occurred_at"]) <= parse_instant(m[0]):
                continue
            hits += 1
            poor += bool(bad)
            paid += any(not p["reversed"] for p in book["service_payments"].get(key[1], []))
            if m[0]:
                delays.append((parse_instant(m[0]) - parse_instant(asked)).total_seconds() / 3600)
        out[policy] = {"people": len(people), "qualified": hits, "later_rated_poor": poor, "paid_so_far": paid,
                       "median_delay_hours": round(sorted(delays)[len(delays) // 2], 1) if delays else None}
    out["note"] = "Counts only. They cannot show how Meta's delivery would respond to a change."
    return out


def summary(rows):
    return {"rows": len(rows), "categories": dict(sorted(Counter(r["category"] for r in rows).items())),
            "by_event": {e: dict(sorted(Counter(r["category"] for r in rows if r["old_event"] == e).items()))
                         for e in sorted({r["old_event"] for r in rows if r["old_event"]})}, "transmitted": 0}
