#!/usr/bin/env python3
"""Read the onboarding forms (Groundwork's groundwork.onboardings table), SELECT only.

Source: SUPABASE_CONNECTION_STRING (psycopg, read-only transaction) or --from-json with rows exported
through the Supabase MCP (same columns as SQL below). Token columns are never selected.
Matches each form to clients.json by Stripe customer id, then phone, then business name.
The onboarding form is the source of truth when it conflicts with a call (Nik, 2026-12-10).
Usage:
  venv/bin/python scripts/onboarding_read.py [--client hex-roofing] [--from-json rows.json] [--full]
Writes data/onboarding_read/<slug or _all>/<date>.json.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.common import die, load_json, norm_phone, redact, save_json  # noqa: E402

SQL = """select o.id, c.slug as client_slug, c.name as client_name, o.status, o.business_name, o.first_name,
 o.phone, o.email, o.trade, o.town, o.stripe_customer_id, o.answers, o.steps_done, o.forwarding_number,
 o.gbp_location_name, o.gbp_invite_checked_at, o.sent_at, o.opened_at, o.last_activity_at, o.submitted_at,
 o.reminders_sent, o.expires_at, o.created_at
 from groundwork.onboardings o left join groundwork.clients c on c.id = o.client_id order by o.created_at"""
SECTIONS = ["business", "services", "why", "hours", "photos", "google", "rates", "finish"]


def from_db(dsn):
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(dsn, connect_timeout=15, row_factory=dict_row) as con:
        con.read_only = True
        with con.cursor() as cur:
            cur.execute(SQL)
            return [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in cur.fetchall()]


def norm_name(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower().replace("and", ""))


def match(row, cs):
    for c in cs:
        if row.get("stripe_customer_id") and row["stripe_customer_id"] == c.get("stripe_customer_id"):
            return c, "stripe"
    p = norm_phone(row.get("phone") or "")
    for c in cs:
        if p and p in {norm_phone(c.get("report_phone") or ""), norm_phone(c.get("gbp_phone") or "")}:
            return c, "phone"
    n = norm_name(row.get("business_name"))
    for c in cs:
        if n and (n in norm_name(c["name"]) or norm_name(c["name"]) in n):
            return c, "name"
    return None, None


def summary(row):
    a = row.get("answers") or {}
    b, g = a.get("business") or {}, a.get("google") or {}
    return {"business_name": b.get("businessName") or row.get("business_name"), "first_name": b.get("firstName") or row.get("first_name"),
            "mobile": b.get("mobile") or row.get("phone"), "customer_phone": b.get("customerPhone"), "town": b.get("town") or row.get("town"),
            "serves_at": b.get("servesAt"), "years_trading": b.get("yearsTrading") or (a.get("why") or {}).get("yearsTrading"),
            "services": [s["name"] for s in (a.get("services") or {}).get("items", []) if s.get("name") and s.get("status") in ("main", "do")],
            "excluded_services": [s["name"] for s in (a.get("services") or {}).get("items", []) if s.get("name") and s.get("status") == "dont"],
            "service_notes": (a.get("services") or {}).get("avoid") or "",
            "towns": (a.get("areas") or {}).get("towns") or [], "has_google_profile": g.get("hasProfile"),
            "hours": a.get("hours"), "missing_sections": [s for s in SECTIONS if s not in (row.get("steps_done") or [])]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--from-json")
    ap.add_argument("--full", action="store_true", help="include the raw answers in the saved JSON")
    a = ap.parse_args()
    from lib.common import onboarding_url
    dsn = onboarding_url()
    if a.from_json:
        rows, source = load_json(a.from_json), f"json {os.path.basename(a.from_json)}"
    elif dsn:
        try:
            rows, source = from_db(dsn), "supabase"
        except Exception as e:
            die(f"database read failed: {redact(e)[:150]}")
    else:
        die("SUPABASE_CONNECTION_STRING is not set on the box; pass --from-json (rows exported via the Supabase MCP, SELECT only)", 0)
    cs = clients.load_all()
    out = []
    for r in rows:
        c, how = match(r, cs)
        if r.get("business_name", "").lower().startswith("nik test") or r.get("status") == "cancelled":
            continue
        item = {"client": c["slug"] if c else None, "matched_by": how, "groundwork_slug": r.get("client_slug"), "status": r.get("status"),
                "submitted_at": r.get("submitted_at"), "opened_at": r.get("opened_at"), "reminders_sent": r.get("reminders_sent"), **summary(r)}
        if a.full:
            item["answers"] = r.get("answers")
        out.append(item)
    if a.client:
        out = [x for x in out if x["client"] == a.client]
        if not out:
            die(f"no onboarding form found for {a.client}", 0)
    path = save_json("onboarding_read", a.client or "_all", {"source": source, "forms": out})
    print(f"Onboarding forms ({source}): {len(out)} (test and cancelled left out)")
    for x in out[:10]:
        who = x["client"] or f"{x['business_name']} (no client match)"
        miss = f", missing {'/'.join(x['missing_sections'])}" if x["missing_sections"] and x["status"] != "submitted" else ""
        print(f"  {who}: {x['status']}{' ' + x['submitted_at'][:10] if x['submitted_at'] else ''}; {len(x['services'])} services, {len(x['towns'])} towns{miss}")
    print(f"  saved {path}")


if __name__ == "__main__":
    main()
