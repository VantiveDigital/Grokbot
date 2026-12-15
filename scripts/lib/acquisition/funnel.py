"""Stage counts from evidence, in the order things happened. A stage is never inferred from a later one."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import median, quantiles

from lib.local_seo.util import UK, parse_instant

from . import economics
from .identity import unit
from .sources import uk_day, uk_week


def stage_index(case, identity):
    idx = defaultdict(list)
    for s in case.get("stages") or []:
        key = ("business", s["business"]) if s.get("business") else unit(identity, s["contact"])
        idx[key].append(s)
    return idx


def fit(stages):
    """Latest dated verdict wins; undated or contradictory evidence without dates stays a conflict."""
    good = [s for s in stages if s["stage"] == "fit_good"]
    poor = [s for s in stages if s["stage"] == "fit_poor"]
    if good and poor:
        dated = [s for s in good + poor if s.get("occurred_at")]
        if len(dated) < len(good + poor):
            return "conflict"
        return "verified" if max(dated, key=lambda s: parse_instant(s["occurred_at"]))["stage"] == "fit_good" else "poor"
    return "verified" if good else "poor" if poor else "unknown"


def business_minutes(start, end, hours):
    """Minutes between two instants that fall on weekdays inside the calling hours, UK time."""
    a, b = parse_instant(start).astimezone(UK), parse_instant(end).astimezone(UK)
    total, day = 0.0, a.date()
    while day <= b.date():
        if day.weekday() < 5:
            opens = datetime(day.year, day.month, day.day, hours[0], tzinfo=UK)
            shuts = datetime(day.year, day.month, day.day, hours[1], tzinfo=UK)
            total += max(0.0, (min(b, shuts) - max(a, opens)).total_seconds() / 60)
        day += timedelta(days=1)
    return total


def spread(values):
    if not values:
        return {"n": 0, "median": None, "upper_quartile": None}
    return {"n": len(values), "median": round(median(values), 1),
            "upper_quartile": round(quantiles(values, n=4)[2], 1) if len(values) > 1 else None}


def build(case, identity, attributed, delivery, cfg):
    new = [r for r in attributed if r["status"] == "new"]
    meta = [r for r in new if r["channel"] == "meta"]
    idx = stage_index(case, identity)
    key = lambda r: (r["unit_kind"], r["unit"])  # noqa: E731
    units = {r["unit"] for r in new}
    subs = {}
    for s in case.get("subscriptions") or []:
        subs.setdefault(s["business"], s)
    book = economics.ledger(case, units)
    status = economics.payment_status(case, book, units, cfg)
    payers = {r["business"] for r in status if r["state"] == "paid"}
    # Cash without a subscription record is still a payment, and still worth flagging.
    cash_only = {b for b, p in book["service_payments"].items() if b in units and any(not x["reversed"] for x in p)} - payers
    fits = {r["unit"]: fit(idx[key(r)]) for r in new}
    has = lambda r, *names: any(s["stage"] in names for s in idx[key(r)])  # noqa: E731
    spend = delivery["spend_minor"] if not set(delivery["gaps"]) - {"no_control_total", "spend_differs_from_control", "lead_counters_disagree"} else None
    count = lambda rows, test: sum(1 for r in rows if test(r))  # noqa: E731
    known = {n for n, s in (case.get("sources") or {}).items() if s.get("complete")}
    covers = ((case.get("sources") or {}).get("stages") or {}).get("covers")
    seen = lambda name: "stages" in known and (covers is None or name in covers)  # noqa: E731
    st, sb, ld = seen("fit_good"), "subscriptions" in known, "ledger" in known and not book["uncertain"]
    out = {
        "raw_requests": len(identity["requests"]), "tests_excluded": identity["tests_excluded"],
        "new_contacts": len({c for r in new for c in r["contacts"]}),
        "new_units": len(new), "new_businesses": count(new, lambda r: r["unit_kind"] == "business"),
        "unresolved_contacts": count(new, lambda r: r["unit_kind"] == "contact"),
        "returning_businesses": count(attributed, lambda r: r["status"] == "returning"),
        "first_asked_before_window": count(attributed, lambda r: r["status"] == "earlier"),
        "fit": {k: sum(v == k for v in fits.values()) for k in ("verified", "poor", "unknown", "conflict")} if st else None,
        "attempted": count(new, lambda r: has(r, "attempt")) if seen("attempt") else None,
        "reached": count(new, lambda r: has(r, "conversation")) if seen("conversation") else None,
        "booked": count(new, lambda r: has(r, "booked")) if seen("booked") else None,
        "attended": count(new, lambda r: has(r, "attended")) if seen("attended") else None,
        "demo_built": count(new, lambda r: has(r, "demo_built")) if seen("demo_built") else None,
        "signed": sum(b in units for b in subs) if sb else None,
        "signed_without_booking": count([r for r in new if r["unit"] in subs], lambda r: not has(r, "booked")) if seen("booked") and sb else None,
        "signups_without_request": len(set(subs) - {r["unit"] for r in attributed}) if sb else None,
        "first_service_payers": len(payers | cash_only) if ld else None,
        "payment_states": dict(sorted(Counter(r["state"] for r in status).items())),
        "service_not_due": sum(r["state"] == "not_due" for r in status),
        "mature_signups": sum(r["first_due_mature"] for r in status),
        "second_payment": {"eligible": sum(r["second_due_mature"] for r in status),
                           "paid": sum(r["second_due_mature"] and r["second_paid"] for r in status)},
        "cash_without_subscription": len(cash_only),
    }
    m_units = {r["unit"] for r in meta}
    m_paid = len((payers | cash_only) & m_units)
    m_fit = sum(fits[u] == "verified" for u in m_units)
    m_signed = sum(b in m_units for b in subs)
    money = {
        "media_spend_minor": delivery["spend_minor"],
        "cost_per_new_contact_minor": economics.per(spend, len({c for r in meta for c in r["contacts"]})),
        "cost_per_new_business_minor": economics.per(spend, len(meta)),
        "cost_per_verified_fit_minor": economics.per(spend, m_fit) if st else None,
        "cost_per_signup_minor": economics.per(spend, m_signed) if sb else None,
        "observed_paid_media_cac_minor": economics.per(spend, m_paid) if ld else None,
        "service_gross_minor": book["gross"]["service"] if ld else None, "setup_gross_minor": book["gross"]["setup"] if ld else None,
        "refunds_minor": sum(book["refunds"].values()) if ld else None, "net_minor": book["net_total"] if ld else None,
        "disputed_minor": book["disputed_minor"] if ld else None, "payments_pending": book["pending"],
        "paid_run_rate_minor": run_rate_for(status, ld), "contribution_minor": None, "ledger_gaps": book["gaps"],
        "contribution_note": "unknown: fees, delivery time and labour are not recorded",
        "cac_note": "media only, and provisional while any signup has not reached its first due date",
    }
    costs = case.get("variable_costs_minor")
    if costs is not None and ld and spend is not None and book["net_total"] is not None:
        money["contribution_minor"] = book["net_total"] - costs - spend
        money["contribution_note"] = "partial estimate: recorded variable costs only, Nik's time excluded"
    contact_first = {}
    for r in new:
        tries = [s for s in idx[key(r)] if s["stage"] == "attempt" and s.get("occurred_at") and parse_instant(s["occurred_at"]) >= parse_instant(r["first_request_at"])]
        if tries:
            contact_first[r["unit"]] = min(tries, key=lambda s: parse_instant(s["occurred_at"]))["occurred_at"]
    speed = {"elapsed_minutes": spread([(parse_instant(t) - parse_instant(next(r["first_request_at"] for r in new if r["unit"] == u))).total_seconds() / 60 for u, t in contact_first.items()]),
             "business_minutes": spread([business_minutes(next(r["first_request_at"] for r in new if r["unit"] == u), t, cfg["sales_hours"]) for u, t in contact_first.items()])}
    weeks = defaultdict(lambda: Counter())
    spend_week = Counter()
    for r in delivery["rows"]:
        spend_week[uk_week(r["date"])] += r["spend_minor"]
    for r in new:
        w = weeks[uk_week(uk_day(r["first_request_at"]))]
        w["requests"] += 1
        w["signed"] += r["unit"] in subs
        w["paid"] += r["unit"] in payers | cash_only
        if r["channel"] == "meta":
            weeks[uk_week(r["touch_week_day"])]["meta_touches"] += 1
    cohorts = [{"week": w, "new": weeks[w]["requests"], "signed": weeks[w]["signed"], "paid": weeks[w]["paid"], "meta_touches": weeks[w]["meta_touches"],
                "spend_minor": spend_week.get(w, 0) if spend is not None else None} for w in sorted(set(weeks) | set(spend_week))]
    if "requests" not in known:
        # Without one record per person, a zero here would only mean "we did not look".
        out = {k: 0 if k == "mature_signups" else {} if k == "payment_states" else None for k in out}
        money = {k: None if k.endswith("_minor") and k != "media_spend_minor" else v for k, v in money.items()}
        cohorts = [{"week": c["week"], "new": None, "signed": None, "paid": None, "meta_touches": None, "spend_minor": c["spend_minor"]} for c in cohorts]
    return {"counts": out, "money": money, "cohorts": cohorts, "speed_to_call": speed, "payment_rows": status, "fits": fits}


def run_rate_for(status, ledger_ok):
    return economics.run_rate(status) if ledger_ok else None


def bridge_view(case, active_adsets, launched_on):
    """The live Bridge's own sums (funnel.ts), reproduced so every difference can be explained."""
    ads = {a["ad"]: a for a in case.get("ads") or []}
    spend = sum(r["spend_minor"] for r in case.get("delivery") or [] if ads.get(r["ad"], {}).get("adset") in active_adsets and r["date"] >= launched_on)
    if not case.get("requests"):
        return {"spend_minor": spend, "leads": None, "genuine": None, "clients": None, "per_lead_minor": None, "per_client_minor": None}
    first = {}
    for r in sorted(case.get("requests") or [], key=lambda r: parse_instant(r["occurred_at"])):
        if r.get("click_tag") and uk_day(r["occurred_at"]) >= launched_on:
            first.setdefault(r.get("contact") or r["request_id"], r)
    poor = {s.get("contact") for s in case.get("stages") or [] if s["stage"] == "fit_poor"}
    bought = {e["contact"] for e in case.get("platform_events") or [] if e["event"] == "Purchase"}
    people = set(first)
    return {"spend_minor": spend, "leads": len(people), "genuine": len(people - poor), "clients": len(people & bought),
            "per_lead_minor": economics.per(spend, len(people)), "per_client_minor": economics.per(spend, len(people & bought))}
