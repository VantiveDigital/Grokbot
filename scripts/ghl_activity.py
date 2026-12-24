#!/usr/bin/env python3
"""Calls to the business line, enquiries, missed calls, text-backs, forms and live chats,
per London day, from a client's own GHL sub-account. Port of Groundwork collectGhl + tallyMessages.

These are CALLS TO YOUR BUSINESS LINE (GHL), not Google call taps.

Rules (copied from src/lib/clients/collect-ghl.ts):
- Enquiry: the contact's first real-channel message that London day is inbound.
- Inbound call: TYPE_CALL inbound. Missed: no-answer, busy, failed, voicemail, canceled, cancelled.
- Texted back: outbound SMS to that contact within 15 min after, or in the 24 h before.
- Live chat: one inbound TYPE_LIVE_CHAT per conversation per day.
- Form fills: max(GET /forms/submissions meta.total for the day, new contacts whose source matches form|survey|ai_studio).
- Junk dropped: "(example)...", "zz...", word "test", tag "test", owner test phone (from owner.json / VANTIVE_OWNER_PHONE).
- Limits: contacts 20 pages x 100, conversations 10 pages x 100, 100 messages per conversation.

Token: env GHL_TOKEN_<locationId> (GHL_VANTIVE_PIT for VANTIVE's own location). Read-only.
Usage:
  venv/bin/python scripts/ghl_activity.py --client daz-roofing [--days 30 | --from D --to D] [--no-save]
Default window: the last --days London days ending yesterday (today is still filling in).
Writes data/ghl_activity/<slug>/<date>.json.
"""
import argparse
import os
import re
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.common import add_days, die, london_day, london_midnight, norm_phone, parse_dt, save_json, uk_today  # noqa: E402
from lib.ghl import Ghl, GhlError, token_for  # noqa: E402

CHANNEL = re.compile(r"^TYPE_(CALL|SMS|LIVE_CHAT|EMAIL|FACEBOOK|INSTAGRAM|GMB|WHATSAPP|WEBCHAT)$")
MISSED = {"no-answer", "busy", "failed", "voicemail", "canceled", "cancelled"}
TEXT_BACK_MINUTES = 15
import json as _j, os as _o, pathlib as _p
_OWNER = _o.environ.get("VANTIVE_OWNER_PHONE") or (_j.loads((_p.Path(__file__).resolve().parent.parent/"owner.json").read_text()).get("owner_phone","") if (_p.Path(__file__).resolve().parent.parent/"owner.json").exists() else "")
TEST_PHONES = {norm_phone(_OWNER)} if _OWNER else set()
ZERO = {"inbound_enquiries": 0, "inbound_calls": 0, "missed_calls": 0, "missed_calls_texted": 0, "agent_enquiries": 0}


def is_junk(name, tags, phone):
    name = (name or "").strip()
    if re.match(r"^\(example\)", name, re.I) or re.match(r"^zz\b", name, re.I) or re.search(r"\btest\b", name, re.I):
        return True
    if any(re.search("test", t or "", re.I) for t in (tags or [])):
        return True
    return norm_phone(phone) in TEST_PHONES if phone else False


def is_form(c):
    return bool(re.search(r"form|survey|ai_studio", c.get("source") or "", re.I) or
                re.search(r"form|survey", (c.get("attributionSource") or {}).get("medium") or "", re.I))


def tally(messages):
    days = {}

    def row(dt):
        return days.setdefault(london_day(dt), dict(ZERO))
    texts = [m for m in messages if m["messageType"] == "TYPE_SMS" and m["direction"] == "outbound"]
    first = {}
    for m in messages:
        if not CHANNEL.match(m["messageType"] or ""):
            continue
        k = (m["contactId"], london_day(m["at"]))
        if k not in first or m["at"] < first[k]["at"]:
            first[k] = m
    for m in first.values():
        if m["direction"] == "inbound":
            row(m["at"])["inbound_enquiries"] += 1
    chats = set()
    for m in messages:
        if m["messageType"] == "TYPE_CALL" and m["direction"] == "inbound":
            r = row(m["at"])
            r["inbound_calls"] += 1
            if str(m.get("status")) in MISSED:
                r["missed_calls"] += 1
                for s in texts:
                    if s["contactId"] != m["contactId"]:
                        continue
                    gap = (s["at"] - m["at"]).total_seconds()
                    if (0 <= gap <= TEXT_BACK_MINUTES * 60) or (-24 * 3600 <= gap < 0):
                        r["missed_calls_texted"] += 1
                        break
        elif m["messageType"] == "TYPE_LIVE_CHAT" and m["direction"] == "inbound":
            k = (m["conversationId"], london_day(m["at"]))
            if k in chats:
                continue
            chats.add(k)
            row(m["at"])["agent_enquiries"] += 1
    return days


def collect(api, loc, frm, to):
    start = london_midnight(frm)
    end = london_midnight(add_days(to, 1))
    limits = []
    added, junk = [], set()
    for page in range(1, 21):
        j = api.search_contacts({"locationId": loc, "page": page, "pageLimit": 100,
                                 "filters": [{"field": "dateAdded", "operator": "range", "value": {"gte": start.isoformat().replace("+00:00", "Z")}}]})
        rows = j.get("contacts") or []
        for c in rows:
            name = c.get("contactName") or " ".join(x for x in (c.get("firstName"), c.get("lastName")) if x)
            (junk.add(c["id"]) if is_junk(name, c.get("tags"), c.get("phone")) else added.append(c))
        if len(rows) < 100:
            break
        if page == 20:
            limits.append("contacts capped at 2,000")
    convs, after = [], None
    for page in range(10):
        p = {"locationId": loc, "limit": 100, "sortBy": "last_message_date", "sort": "desc"}
        if after:
            p["startAfterDate"] = after
        rows = api.get("/conversations/search", p).get("conversations") or []
        smillis = start.timestamp() * 1000
        convs += [c for c in rows if (c.get("lastMessageDate") or 0) >= smillis and not (c.get("contactId") in junk)
                  and not is_junk(c.get("fullName") or c.get("contactName"), c.get("tags"), c.get("phone"))]
        if len(rows) < 100 or (rows[-1].get("lastMessageDate") or 0) < smillis:
            break
        after = rows[-1]["lastMessageDate"]
        if page == 9:
            limits.append("conversations capped at 1,000")
    messages = []
    for c in convs:
        j = api.get(f"/conversations/{c['id']}/messages", {"limit": 100})
        ms = (j.get("messages") or {}).get("messages") or []
        if len(ms) >= 100:
            limits.append("a conversation hit the 100-message cap")
        for m in ms:
            at = parse_dt(m.get("dateAdded"))
            if not at or at < start or at >= end:
                continue
            messages.append({"conversationId": c["id"], "contactId": m.get("contactId"), "messageType": m.get("messageType"),
                             "direction": m.get("direction"), "status": m.get("status") or ((m.get("meta") or {}).get("call") or {}).get("status"),
                             "at": at})
    t = tally(messages)
    per_day, forms_by = {}, {}
    for c in added:
        at = parse_dt(c.get("dateAdded"))
        if not at:
            continue
        d = london_day(at)
        per_day[d] = per_day.get(d, 0) + 1
        if is_form(c):
            forms_by[d] = forms_by.get(d, 0) + 1
    out, d = {}, frm
    while d <= to:
        try:
            fj = api.get("/forms/submissions", {"locationId": loc, "startAt": d, "endAt": d, "limit": 1})
            ftotal = (fj.get("meta") or {}).get("total") or len(fj.get("submissions") or [])
        except GhlError:
            ftotal = 0
        out[d] = {**t.get(d, dict(ZERO)), "new_contacts": per_day.get(d, 0), "form_fills": max(ftotal, forms_by.get(d, 0))}
        d = add_days(d, 1)
    return out, {"contacts": len(added), "junk_contacts": len(junk), "conversations": len(convs), "messages": len(messages)}, sorted(set(limits))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True)
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--from", dest="frm")
    ap.add_argument("--to")
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    c = clients.get(a.client)
    loc = c.get("ghl_location_id")
    if not loc:
        die(f"{c['slug']}: no GHL location id in clients.json", 0)
    if not token_for(loc):
        die(f"{c['slug']}: no token for this client (set GHL_TOKEN_{loc})", 0)
    to = a.to or add_days(uk_today().isoformat(), -1)
    frm = a.frm or add_days(to, -(a.days - 1))
    try:
        days, counts, limits = collect(Ghl(loc), loc, frm, to)
    except GhlError as e:
        die(f"{c['slug']}: GHL error: {e}")
    keys = ["inbound_enquiries", "inbound_calls", "missed_calls", "missed_calls_texted", "form_fills", "agent_enquiries", "new_contacts"]
    tot = {k: sum(v[k] for v in days.values()) for k in keys}
    tot["leads"] = tot["inbound_enquiries"] + tot["form_fills"]
    tot["missed_not_texted"] = sum(max(0, v["missed_calls"] - v["missed_calls_texted"]) for v in days.values())
    tot["text_back_seen"] = tot["missed_calls_texted"] > 0
    payload = {"client": c["slug"], "location": loc, "from": frm, "to": to, "totals": tot, "days": days, "counts": counts,
               "limits_hit": limits, "labels": {"inbound_calls": "calls to your business line (GHL), not Google call taps"}}
    path = None if a.no_save else save_json("ghl_activity", c["slug"], payload)
    print(f"{c['name']}: business line {frm} to {to} ({len(days)} London days)")
    print(f"  enquiries {tot['inbound_enquiries']}, form fills {tot['form_fills']}, live chats {tot['agent_enquiries']}, new contacts {tot['new_contacts']}")
    print(f"  calls to your business line {tot['inbound_calls']}, missed {tot['missed_calls']}, texted back {tot['missed_calls_texted']}")
    if tot["missed_not_texted"] and tot["text_back_seen"]:
        print(f"  WATCH: {tot['missed_not_texted']} missed calls not texted back")
    print(f"  read {counts['conversations']} conversations, {counts['messages']} messages; {counts['junk_contacts']} junk/test contacts skipped")
    if limits:
        print("  limits: " + "; ".join(limits))
    if path:
        print(f"  saved {path}")


if __name__ == "__main__":
    main()
