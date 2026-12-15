#!/usr/bin/env python3
"""Read-only evidence collector for client_success.py. No paid calls, no writes to any service.

Sources: Groundwork (SUPABASE_READONLY_URL), Stripe (STRIPE_RESTRICTED_KEY), the client's
GHL sub-account (GHL_TOKEN_<locationId>), Google Business Profile (GOOGLE_*, GBP_REFRESH_TOKEN)
and the public website. A source that fails is recorded as an error, never as zero.
Message bodies and phone numbers are not stored: contacts are hashed, texts reduced to a kind.

  python scripts/collect_evidence.py --client SLUG [--client SLUG ...] | --all
"""
import argparse
import hashlib
import json
import os
import re
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ghl_activity import is_form, is_junk  # noqa: E402
from lib.common import UK, parse_dt, redact, save_json, stripe_key, uk_today  # noqa: E402

GHL_DAYS = 45
PLATFORMS = {"Checkatrade": "checkatrade.com", "MyBuilder": "mybuilder.com", "Bark": "bark.com",
             "TrustATrader": "trustatrader.com", "Rated People": "ratedpeople.com", "Trustpilot": "trustpilot.com"}

CLIENT_SQL = """
select c.id::text as client_id, c.slug, c.name, c.status, c.website_url, c.reports_enabled,
       c.reports_opt_out, c.reports_since::text as reports_since, c.report_phone,
       c.agency_contact_id, c.stripe_subscription_id, c.current_period_end,
       c.billing_status, g.location_id as ghl_location_id, l.id::text as location_id,
       l.gbp_account_id, l.gbp_location_id, l.city as town, l.grid_size, l.grid_radius_km,
       l.lat, l.lng, o.first_name, o.answers
from clients c
left join locations l on l.client_id=c.id and l.is_primary
left join ghl_connections g on g.client_id=c.id
left join lateral (select first_name, answers from onboardings where client_id=c.id
                   and status='submitted' order by submitted_at desc limit 1) o on true
where c.slug = any(%s) or (%s and c.status in ('active','setting_up'))
order by c.slug
"""
SCANS_SQL = """
select s.id::text as scan, s.created_at as at, s.completed_at, s.grid_generation, k.term, p.position, p.competitors,
       p.no_results, g.row, g.col,
       case when s.request_count between 0 and s.keyword_count * s.point_count
            then s.keyword_count * s.point_count - s.request_count end as failed_points
from rank_scans s join rank_snapshots p on p.scan_id=s.id join keywords k on k.id=p.keyword_id
join grid_points g on g.id=p.grid_point_id
where s.location_id=%s::uuid and s.status='complete' order by s.created_at
"""
GRIDS_SQL = """
select generation, row, col, lat, lng, town from grid_points where location_id=%s::uuid order by generation, row, col
"""
ACTIVITY_SQL = """
select kind, summary, occurred_at, detail->>'messageId' as message_id
from activity_log where client_id=%s::uuid order by occurred_at
"""
VIEWS_SQL = "select max(last_seen_at) as viewed, min(created_at) as shared from report_shares where client_id=%s::uuid and revoked_at is null"
STATS_SQL = """
select case when day > current_date - 31 then 'now' else 'before' end as half, count(*) as days,
       count(inbound_calls) as ghl_days, sum(inbound_calls) as inbound_calls,
       count(calls) as google_days, sum(calls) as google_call_taps,
       count(*) filter (where source_errors::text <> '{}') as error_days
from client_daily_stats where client_id=%s::uuid and day > current_date - 61 and day < current_date group by 1
"""


def now_iso():
    return datetime.now(UK).isoformat(timespec="seconds")


def rows(cur, sql, params):
    cur.execute(sql, params)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def guarded(fn, *args):
    try:
        return dict(fn(*args), collected_at=now_iso())
    except Exception as exc:
        return {"error": redact(f"{type(exc).__name__}: {exc}")[:160], "collected_at": now_iso()}


def groundwork(cur, c):
    activity = rows(cur, ACTIVITY_SQL, (c["client_id"],))
    scans = {}
    third = []
    for r in rows(cur, SCANS_SQL, (c["location_id"],)):
        s = scans.setdefault(r["scan"], {"at": r["at"].isoformat(), "grid_generation": r["grid_generation"],
                                        "size": c["grid_size"], "radius_km": float(c["grid_radius_km"] or 0),
                                        "centre": f"{c['lat']},{c['lng']}", "provider": "dataforseo", "terms": {},
                                        "scan": r["scan"], "failed_points": r["failed_points"],
                                        "completed_at": r["completed_at"].isoformat() if r["completed_at"] else None})
        s["terms"].setdefault(r["term"], []).append({
            "position": r["position"], "row": r["row"], "col": r["col"], "no_results": r["no_results"],
            "competitors": [{k: x.get(k) for k in ("rank", "title", "placeId", "domain", "votes", "rating")}
                            for x in r["competitors"] or [] if (x.get("rank") or 99) <= 3]})
    grids = {}
    for r in rows(cur, GRIDS_SQL, (c["location_id"],)):
        grids.setdefault(str(r["generation"]), []).append({"row": r["row"], "col": r["col"], "lat": float(r["lat"]),
                                                           "lng": float(r["lng"]), "town": r["town"]})
    ordered = sorted(scans.values(), key=lambda s: s["at"])
    latest_scan = max(scans, key=lambda k: scans[k]["at"]) if scans else None
    for r in rows(cur, SCANS_SQL, (c["location_id"],)):
        if r["scan"] == latest_scan:
            third += [x["votes"] for x in (r["competitors"] or []) if x.get("rank") == 3 and isinstance(x.get("votes"), int)]
    third = sorted(v for v in third if v >= 5)
    live = next((a["occurred_at"].astimezone(UK).date().isoformat() for a in activity if a["kind"] == "profile.live"), None)
    views = rows(cur, VIEWS_SQL, (c["client_id"],))[0]
    halves = {r["half"]: r for r in rows(cur, STATS_SQL, (c["client_id"],))}
    trends = {}
    for key, seen in (("inbound_calls", "ghl_days"), ("google_call_taps", "google_days")):
        a, b = halves.get("now"), halves.get("before")
        if a and b and a[seen] >= 25 and b[seen] >= 25:  # only compare like, complete windows
            trends[key] = {"now": int(a[key]), "before": int(b[key])}
    done = []
    kinds = [a["kind"] for a in activity]
    if "profile.live" in kinds:
        done.append("Google profile set up and live")
    services = [a["summary"] for a in activity if a["kind"] == "profile.services" and "Added" in a["summary"]]
    if services:
        done.append("services added to your profile")
    if "photos.published" in kinds:
        done.append("your job photos published")
    if c["website_url"]:
        done.append("website built")
    answers = c["answers"] or {}
    asked = answers.get("services") or {}
    onboarding = {"services": [{"name": i["name"], "status": i.get("status")} for i in asked.get("items") or [] if i.get("name")],
                  "avoid": bool((asked.get("avoid") or "").strip()),
                  "towns": (answers.get("areas") or {}).get("towns") or []} if answers else None
    return {
        "client_id": c["client_id"], "scans": ordered, "grids": grids, "onboarding": onboarding, "work_done": done, "trends": trends,
        "third_place_typical": third[len(third) // 2] if third else None,
        "platforms_given": [p["name"] for p in (answers.get("why") or {}).get("platforms", [])
                            if p.get("link") or p.get("reviews")],
        "reporting": {
            "reports_enabled": c["reports_enabled"], "opted_out": c["reports_opt_out"],
            "reports_since": c["reports_since"], "live_since": c["reports_since"] or live,
            "recipient_verified": bool(c["report_phone"]) and c["report_phone"] == (answers.get("google") or {}).get("alertMobile", c["report_phone"]),
            "viewed": views["viewed"].isoformat() if views["viewed"] else None,
            "sends": [{"at": a["occurred_at"].isoformat(), "message_id": a["message_id"], "status": "sent"}
                      for a in activity if a["kind"] == "report.sent"],
        },
    }


def stripe(c):
    sub = c["stripe_subscription_id"]
    if not sub:
        raise ValueError("no subscription id on the client")
    r = requests.get(f"https://api.stripe.com/v1/subscriptions/{sub}",
                     headers={"Authorization": "Bearer " + stripe_key()}, timeout=20)
    if not r.ok:
        raise RuntimeError(f"Stripe HTTP {r.status_code}")
    s = r.json()
    item = s["items"]["data"][0]
    end = item.get("current_period_end") or s.get("current_period_end")
    return {"subscription_id": s["id"], "status": s["status"], "amount": item["price"]["unit_amount"],
            "period_end": datetime.fromtimestamp(end, UK).isoformat() if end else None,
            "cancel_at_period_end": s.get("cancel_at_period_end")}


def text_kind(message):
    body = message.get("body") or ""
    if message.get("messageType") == "TYPE_SMS_REVIEW_REQUEST":
        return "review_request"
    if re.search(r"we (just )?missed your call", body, re.I) and message.get("source") != "workflow":
        return "native_textback"
    if message.get("source") == "workflow":
        if re.search(r"sorry we missed you", body, re.I):
            return "textback"
        if re.search(r"still happy to help", body, re.I):
            return "reminder"
    return "other"


def contact_ref(location, contact):
    return hashlib.sha256(f"{location}:{contact}".encode()).hexdigest()[:10]


def form_events(api, loc, start, limits):
    """Website form enquiries, found as new contacts whose source is a form."""
    out = []
    for page in range(1, 21):
        found = api.search_contacts({"locationId": loc, "page": page, "pageLimit": 100, "filters": [
            {"field": "dateAdded", "operator": "range", "value": {"gte": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")}}
        ]}).get("contacts") or []
        for x in found:
            at = parse_dt(x.get("dateAdded"))
            if at and at >= start and is_form(x):
                name = x.get("contactName") or f"{x.get('firstName') or ''} {x.get('lastName') or ''}"
                out.append({"id": f"form:{x['id']}", "at": at.astimezone(UK).isoformat(), "contact": contact_ref(loc, x["id"]),
                            "type": "form", "direction": "inbound", "status": None, "duration": None, "kind": "other",
                            "test": is_junk(name, x.get("tags"), x.get("phone"))})
        if len(found) < 100:
            break
        if page == 20:
            limits.append("contacts capped at 2,000")
    return out


def ghl(c):
    from lib.ghl import Ghl
    loc = c["ghl_location_id"]
    if not loc:
        raise ValueError("no GHL location linked")
    api = Ghl(loc)
    start = datetime.now(UK) - timedelta(days=GHL_DAYS)
    limits, events, convs, after = [], [], [], None
    millis = start.timestamp() * 1000
    for page in range(10):
        params = {"locationId": loc, "limit": 100, "sortBy": "last_message_date", "sort": "desc"}
        if after:
            params["startAfterDate"] = after
        found = api.get("/conversations/search", params).get("conversations") or []
        convs += [x for x in found if (x.get("lastMessageDate") or 0) >= millis]
        if len(found) < 100 or (found[-1].get("lastMessageDate") or 0) < millis:
            break
        after = found[-1]["lastMessageDate"]
        if page == 9:
            limits.append("conversations capped at 1,000")
    events += form_events(api, loc, start, limits)
    for conv in convs:
        msgs = (api.get(f"/conversations/{conv['id']}/messages", {"limit": 100}).get("messages") or {}).get("messages") or []
        if len(msgs) >= 100:
            limits.append("a conversation hit the 100-message cap")
        test = is_junk(conv.get("fullName") or conv.get("contactName"), conv.get("tags"), conv.get("phone"))
        ref = contact_ref(loc, conv.get("contactId"))
        for m in msgs:
            at = parse_dt(m.get("dateAdded"))
            if not at or at < start:
                continue
            kind = m.get("messageType") or ""
            call = (m.get("meta") or {}).get("call") or {}
            if kind == "TYPE_CALL":
                shape = "call"
            elif kind == "TYPE_LIVE_CHAT":
                shape = "chat"
            elif kind in ("TYPE_SMS", "TYPE_SMS_REVIEW_REQUEST"):
                shape = "sms"
            elif "DnD enabled" in (m.get("body") or ""):
                shape = "dnd"
            else:
                continue
            events.append({"id": m["id"], "at": at.astimezone(UK).isoformat(), "contact": ref, "type": shape,
                           "direction": m.get("direction"), "status": m.get("status") or call.get("status"),
                           "duration": call.get("duration"), "kind": text_kind(m), "test": test})
    # one chat per contact per day is one event, not one per message
    seen, out = set(), []
    for e in sorted(events, key=lambda e: e["at"]):
        if e["type"] == "chat" and e["direction"] == "inbound":
            key = (e["contact"], e["at"][:10])
            if key in seen:
                continue
            seen.add(key)
        out.append(e)
    return {"location_id": loc, "from": start.date().isoformat(), "to": uk_today().isoformat(),
            "events": out, "limits_hit": sorted(set(limits))}


def google(c):
    from lib import gbp
    loc = c["gbp_location_id"]
    if not loc:
        raise ValueError("no Google profile linked")
    today = uk_today()
    days = gbp.fetch_daily(loc, today - timedelta(days=30), today)
    if not days:
        raise RuntimeError("Google returned no performance data")
    total = gbp.sum_range(days, days[0]["date"], days[-1]["date"], False)
    raw, count, rating = gbp.list_reviews(c["gbp_account_id"], loc)
    return {"gbp_location_id": loc, "from": days[0]["date"], "to": days[-1]["date"],
            "calls": total["calls"], "websiteClicks": total["websiteClicks"], "views": total["views"],
            "reviews": {"total": count if count is not None else len(raw), "rating": rating,
                        "unreplied": sum(1 for r in raw if not r.get("reviewReply"))}}


def page_text(url):
    """The page and its own scripts, so client-rendered sites are still readable."""
    host = urlparse(url).netloc
    first = requests.get(url, timeout=20, headers={"User-Agent": "VANTIVE site check"})
    first.raise_for_status()
    parts = [first.text]
    for src in re.findall(r'<script[^>]+src="([^"]+\.js[^"]*)"', first.text)[:12]:
        full = urljoin(first.url, src)
        if urlparse(full).netloc == host:
            parts.append(requests.get(full, timeout=20).text[:3_000_000])
    return "\n".join(parts)


def review_claims(text, platforms_given):
    """Third-party review claims the onboarding form does not support.

    No link to a profile on the page: unsupported. A profile link the form never gave: check it.
    """
    given = {p.lower() for p in platforms_given}
    out = {"unsupported_claims": [], "claims_to_check": []}
    for name, domain in PLATFORMS.items():
        claim = re.search(rf"(via|reviewed on|reviews (on|at))[^\"'<>]{{0,60}}\b{name}\b", text, re.I)
        if not claim or name.lower() in given:
            continue
        linked = re.search(rf"https?://(www\.)?{re.escape(domain)}/(?:[a-z]{{2}}/)*[A-Za-z0-9_-]{{3,}}", text, re.I)
        out["claims_to_check" if linked else "unsupported_claims"].append(f"reviews attributed to {name}")
    return out


def site(c, platforms_given):
    if not c["website_url"]:
        raise ValueError("no website on the client")
    return {"url": c["website_url"], **review_claims(page_text(c["website_url"]), platforms_given)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--client", action="append", default=[])
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    if not a.client and not a.all:
        ap.error("name a --client or pass --all")
    try:
        import psycopg as pg
    except ImportError:
        import psycopg2 as pg
    failed = False
    with closing(pg.connect(os.environ["SUPABASE_READONLY_URL"], connect_timeout=8, sslmode="require")) as db:
        with db.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '20s'")
            cur.execute("SET LOCAL search_path = groundwork")
            clients = rows(cur, CLIENT_SQL, (a.client, a.all))
            missing = set(a.client) - {c["slug"] for c in clients}
            if missing:
                print("Unknown client: " + ", ".join(sorted(missing)), file=sys.stderr)
                return 1
            for c in clients:
                gw = guarded(groundwork, cur, c)
                g = guarded(google, c)
                if gw.get("third_place_typical") and g.get("reviews"):
                    g["reviews"]["third_place_typical"] = gw["third_place_typical"]
                hours = guarded(ghl, c)
                if g.get("reviews") and "events" in hours:
                    g["reviews"]["requests_sent"] = sum(1 for e in hours["events"] if e["kind"] == "review_request")
                evidence = {
                    "identity": {k: c[k] for k in ("client_id", "slug", "name", "status", "town", "first_name",
                                                   "ghl_location_id", "gbp_location_id", "stripe_subscription_id",
                                                   "agency_contact_id")},
                    "groundwork": gw, "stripe": guarded(stripe, c), "ghl": hours, "google": g,
                    "site": guarded(site, c, gw.get("platforms_given", [])),
                }
                save_json("evidence", c["slug"], json.loads(json.dumps(evidence, default=str)))
                errors = [k for k, v in evidence.items() if isinstance(v, dict) and v.get("error")]
                failed = failed or bool(errors)
                print(f"{c['slug']}: saved" + (f" (failed: {', '.join(errors)})" if errors else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
