"""Load a snapshot, cut it to what was known, and reconcile delivery before anything is attributed."""
import json
import os
from collections import Counter
from datetime import date, timedelta

from lib.local_seo.util import UK, EngineError, parse_instant

from . import schemas


def load(path):
    """A snapshot file, or a folder holding exactly one."""
    if os.path.isdir(path):
        files = sorted(f for f in os.listdir(path) if f.endswith(".json") and not f.startswith("expected"))
        if len(files) != 1:
            raise EngineError(f"expected one snapshot in the folder, found {len(files)}")
        path = os.path.join(path, files[0])
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    raw.pop("expected", None)  # test answers are never visible to the engine
    return schemas.upgrade(raw)


def uk_day(instant):
    return parse_instant(instant).astimezone(UK).date().isoformat()


def uk_week(day):
    d = date.fromisoformat(day)
    return (d - timedelta(days=d.weekday())).isoformat()


def day_spine(first, last):
    a, b = date.fromisoformat(first), date.fromisoformat(last)
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


def window_days(case):
    last = (parse_instant(case["window"]["to_exclusive"]).astimezone(UK) - timedelta(microseconds=1)).date().isoformat()
    return day_spine(case["window"]["from"], last)


def as_of_view(case, known_before, occurred_before=None):
    """Facts observed strictly before `known_before` and, when given, that happened before `occurred_before`.

    As-known report: pass only known_before. Restatement of an older period: pass both."""
    known = parse_instant(known_before)
    occurred = parse_instant(occurred_before) if occurred_before else known
    view = dict(case)
    undated = Counter()
    for table in ("requests", "touches", "stages", "ledger", "subscriptions", "platform_events", "delivery"):
        rows = []
        for r in case.get(table) or []:
            seen = parse_instant(r.get("observed_at") or r.get("collected_at") or r.get("sent_at"))
            happened = parse_instant(r.get("occurred_at") or r.get("signed") or r.get("sent_at"))
            if table == "delivery":
                happened = None
                if r["date"] >= occurred.astimezone(UK).date().isoformat():
                    continue
            if seen is None and table in ("stages", "subscriptions") and happened is None:
                undated[table] += 1  # kept, but reported: we cannot prove when it became known
            if (seen is None or seen < known) and (happened is None or happened < occurred):
                rows.append(r)
        if table == "subscriptions":
            # A cancellation after the cut-off had not happened yet in this view.
            rows = [{**r, "cancelled_at": None, "status": "active"} if r.get("cancelled_at") and parse_instant(r["cancelled_at"]) >= occurred else r for r in rows]
        if case.get(table) is not None:
            view[table] = rows
    for block in ("control", "aggregates"):
        read_at = (case.get(block) or {}).get("collected_at")
        if read_at and parse_instant(read_at) >= known:
            view[block] = None  # read after the cut-off, so it was not known then
    view["as_of"], view["occurred_before"] = known.isoformat(), occurred.isoformat()
    view["undated"] = dict(undated)
    return view


def daily_rule(leads):
    """Groundwork sync.ts: the larger of two lead fields."""
    return max(leads.get("lead") or 0, leads.get("onsite") or 0)


def bridge_rule(leads):
    """Groundwork funnel.ts: the first non-zero of three lead fields."""
    return leads.get("lead") or leads.get("pixel") or leads.get("onsite") or 0


def reconcile_delivery(case, cfg):
    """One row per date and ad, checked against a same-scope control total. Never sums repeated pulls."""
    best, duplicates, rejected = {}, 0, Counter()
    allow = set(case.get("account_allowlist") or [])
    for r in case.get("delivery") or []:
        if allow and r.get("account") not in allow:
            rejected["account_not_allowed"] += 1
            continue
        key = (r["date"], r["ad"])
        old = best.get(key)
        if old is not None:
            duplicates += 1
            if old.get("collected_at") == r.get("collected_at") and old["spend_minor"] != r["spend_minor"]:
                rejected["conflicting_revision"] += 1
            if (r.get("collected_at") or "") <= (old.get("collected_at") or ""):
                continue
        best[key] = r
    days = window_days(case)
    closed = [d for d in days if d < uk_day(case["as_of"])] if case.get("as_of") else days
    rows = [r for (d, _), r in sorted(best.items()) if d in set(days)]
    src = (case.get("sources") or {}).get("delivery") or {}
    missing = sorted(set(closed) - {r["date"] for r in rows}) if src.get("expect_every_day") else []
    # A day read before it ended in the UK is provisional, whatever the export says.
    partial = sorted({r["date"] for r in rows if r.get("partial") or (r.get("collected_at") and uk_day(r["collected_at"]) <= r["date"])})
    gaps = []
    if not src.get("complete"):
        gaps.append(src.get("reason") or "delivery_incomplete")
    if missing:
        gaps.append("delivery_days_missing")
    if partial:
        gaps.append("delivery_day_partial")
    if rejected["conflicting_revision"]:
        gaps.append("delivery_revisions_conflict")
    total = sum(r["spend_minor"] for r in rows)
    control = (case.get("control") or {}).get("spend_minor")
    delta = None if control is None else control - total
    if control is None:
        gaps.append("no_control_total")
    elif abs(delta) > cfg["spend_tolerance_minor"]:
        gaps.append("spend_differs_from_control")
    counters = None
    if rows and all(r.get("leads") is not None for r in rows):
        counters = {"daily_sync_rule": sum(daily_rule(r["leads"]) for r in rows),
                    "bridge_rule": sum(bridge_rule(r["leads"]) for r in rows),
                    "on_meta_forms": sum(r["leads"].get("onsite") or 0 for r in rows),
                    "disagreeing_rows": sum(daily_rule(r["leads"]) != bridge_rule(r["leads"]) for r in rows)}
        if counters["disagreeing_rows"]:
            gaps.append("lead_counters_disagree")
    stored = [r.get("leads_stored") for r in rows]
    return {"rows": rows, "spend_minor": total if rows else None, "control_minor": control, "control_delta_minor": delta,
            "days_expected": len(closed), "days_with_delivery": len({r["date"] for r in rows}), "missing_days": missing,
            "partial_days": partial, "duplicates_ignored": duplicates, "rejected": dict(rejected),
            "newest_day": max((r["date"] for r in rows), default=None), "lead_counters": counters,
            "leads_stored": sum(stored) if stored and None not in stored else None,
            "gaps": gaps, "complete": bool(rows) and not gaps}


def by_ad(rows):
    out = {}
    for r in rows:
        a = out.setdefault(r["ad"], {"spend_minor": 0, "impressions": 0, "link_clicks": 0, "landing_views": 0, "leads": 0,
                                     "first_day": r["date"], "last_day": r["date"]})
        a["spend_minor"] += r["spend_minor"]
        a["first_day"], a["last_day"] = min(a["first_day"], r["date"]), max(a["last_day"], r["date"])
        for k in ("impressions", "link_clicks", "landing_views"):
            a[k] = None if a[k] is None or r.get(k) is None else a[k] + r[k]
        lead = daily_rule(r["leads"]) if r.get("leads") is not None else r.get("leads_stored")
        a["leads"] = None if a["leads"] is None or lead is None else a["leads"] + lead
    return out


def form_comparison(platform_by_day, forms_by_day, days, forms_complete=True):
    """Platform actions against stored forms, per UK day. Counts are compared, never matched one to one."""
    rows = []
    for d in days:
        p = platform_by_day.get(d)
        f = forms_by_day.get(d, 0 if forms_complete else None)
        rows.append({"day": d, "platform": p, "forms": f, "difference": None if None in (p, f) else p - f})
    known = [r["difference"] for r in rows if r["difference"] is not None]
    return {"days": len(rows), "unknown_days": len(rows) - len(known), "net": sum(known),
            "absolute": sum(abs(x) for x in known), "disagreeing_days": sum(x != 0 for x in known),
            "excess_platform": sum(x for x in known if x > 0), "excess_forms": -sum(x for x in known if x < 0),
            "differences": [r for r in rows if r["difference"]]}
