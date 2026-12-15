"""First verified touch per new business. Says what is known and why, and never guesses an ad."""
from collections import Counter, defaultdict
from datetime import timedelta

from lib.local_seo.util import parse_instant

from .identity import unit
from .sources import uk_day


def evidence(row, ads, accounts):
    """(level, ad, campaign, reason) that one form or touch can support."""
    meta = (row.get("channel") or "").lower() == "meta"
    if row.get("account") and accounts and row["account"] not in accounts:
        return "unknown", None, None, "other_account"
    if row.get("ad"):
        ad = ads.get(row["ad"])
        if not ad:
            return "channel", None, None, "ad_not_in_account"
        day = uk_day(row["occurred_at"])
        if (ad.get("active_from") and day < ad["active_from"]) or (ad.get("active_to") and day > ad["active_to"]):
            return "channel", None, None, "ad_not_running_that_day"
        return "ad", row["ad"], ad.get("campaign"), "form_lead_id" if row.get("form_lead_id") else "captured_ad_id"
    if row.get("campaign"):
        return "campaign", None, row["campaign"], "campaign_only"
    if row.get("click_tag") or meta:
        return "channel", None, None, "click_tag_only" if row.get("click_tag") else "channel_only"
    if row.get("pipeline_label"):
        return "provisional", None, None, "pipeline_label_only"
    return "unknown", None, None, "no_traceable_source"


PAID = ("ad", "campaign", "channel")


def attribute(case, identity, cfg, days=None, pick="first"):
    days = days or cfg["attribution_window_days"]
    ads = {a["ad"]: a for a in case.get("ads") or []}
    accounts = set(case.get("account_allowlist") or [])
    start = case["window"]["from"]
    prior = set(case.get("prior_customers") or [])
    groups, touches = defaultdict(list), defaultdict(list)
    for r in identity["requests"]:
        if r.get("contact"):
            groups[unit(identity, r["contact"])].append(r)
    for t in case.get("touches") or []:
        touches[unit(identity, t["contact"])].append(t)
    for s in case.get("subscriptions") or []:
        first = groups.get(("business", s["business"]))
        if first and parse_instant(s["signed"]) < parse_instant(first[0]["occurred_at"]):
            prior.add(s["business"])  # they were a client before they ever asked
    out = []
    for key, forms in sorted(groups.items()):
        kind, ref = key
        first = forms[0]
        at = parse_instant(first["occurred_at"])
        row = {"unit": ref, "unit_kind": kind, "contacts": sorted({r["contact"] for r in forms}),
               "first_request": first["request_id"], "first_request_at": first["occurred_at"], "forms": len(forms)}
        if ref in prior:
            row.update(status="returning", level=None, ad=None, campaign=None, channel=None, reason="existing_customer", assists=[])
            out.append(row)
            continue
        if uk_day(first["occurred_at"]) < start:
            row.update(status="earlier", level=None, ad=None, campaign=None, channel=None, reason="first_request_before_window", assists=[])
            out.append(row)
            continue
        candidates = [t for t in touches[key] if at - timedelta(days=days) <= parse_instant(t["occurred_at"]) <= at] + [first]
        candidates.sort(key=lambda t: parse_instant(t["occurred_at"]))
        graded = [(evidence(t, ads, accounts), t) for t in candidates]
        paid = [g for g in graded if g[0][0] in PAID]
        (level, ad, campaign, reason), used = (paid[0 if pick == "first" else -1] if paid else graded[-1])
        later = [evidence(r, ads, accounts) for r in forms[1:]] + [evidence(t, ads, accounts) for t in touches[key] if parse_instant(t["occurred_at"]) > at]
        row.update(status="new", level=level, ad=ad, campaign=campaign, reason=reason,
                   channel="meta" if level in PAID else ("provisional" if level == "provisional" else "unknown"),
                   touch_at=used["occurred_at"], touch_week_day=uk_day(used["occurred_at"]),
                   conflicting_touches=len({(g[0][1], g[0][2]) for g in paid}) > 1,
                   assists=sorted({e[1] for e in later if e[1] and e[1] != ad}))
        out.append(row)
    return out


def coverage(rows):
    new = [r for r in rows if r["status"] == "new"]
    meta = [r for r in new if r["channel"] == "meta"]
    levels = Counter(r["level"] for r in new)
    linked = sum(r["level"] == "ad" for r in meta)
    return {"new": len(new), "meta": len(meta), "levels": dict(sorted(levels.items())), "ad_linked": linked,
            "ad_linked_share": None if not meta else linked / len(meta),
            "unlinked_reasons": dict(sorted(Counter(r["reason"] for r in meta if r["level"] != "ad").items()))}


def sensitivity(case, identity, cfg):
    """How much the answer moves under another window or the last paid touch."""
    base = {r["unit"]: (r["channel"], r["ad"]) for r in attribute(case, identity, cfg)}
    views = {f"first_touch_{d}d": attribute(case, identity, cfg, days=d) for d in cfg["attribution_sensitivity_days"]}
    views[f"last_paid_touch_{cfg['attribution_window_days']}d"] = attribute(case, identity, cfg, pick="last")
    return {name: {"changed": sorted(r["unit"] for r in rows if base[r["unit"]] != (r["channel"], r["ad"]))}
            for name, rows in views.items()}
