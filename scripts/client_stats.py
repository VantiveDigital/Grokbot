#!/usr/bin/env python3
"""Weekly per-client status (Nik: weekly, not nightly). No scan, no spend.

Per client: Google profile this week vs last week and last 30 days vs the 30 before (call taps,
website clicks, directions, views); business line (GHL) 7v7 and 30v30 if a token exists; reviews;
the last map_grid on file. Flags use Groundwork performance.ts rules:
  - drop of 30% or more, only from a base of 5+ (calls = GHL calls to the business line; leads =
    enquiries + forms; VANTIVE addition: the same rule on Google call taps and Google interactions)
  - map slip: top-3 share down 15+ points vs the previous scan of the same keyword
  - unreplied reviews > 0
  - missed calls not texted back, only if text-back was seen working in the window
  - source_errors: any source that failed (a broken source never reads as a low number)
Windows end yesterday for GHL and on Google's last reported day for Google.

Usage:
  venv/bin/python scripts/client_stats.py [--client slug] [--skip-ghl]
Writes data/client_stats/<slug>/<date>.json per client plus data/client_stats/_all/<date>.json.
"""
import argparse
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ghl_activity  # noqa: E402
from lib import clients, gbp, google  # noqa: E402
from lib.common import DATA, add_days, load_json, redact, save_json, uk_today  # noqa: E402
from lib.ghl import Ghl, token_for  # noqa: E402

DROP, MIN_BASE, MAP_SLIP = -0.3, 5, 15


def window(now, before):
    return {"now": now, "before": before, "change": round((now - before) / before, 2) if before > 0 else None}


def drop_flag(kind, label, w):
    if w["before"] >= MIN_BASE and w["change"] is not None and w["change"] <= DROP:
        return {"kind": kind, "severity": "watch", "detail": f"{label} down from {w['before']} to {w['now']} in the last 30 days."}
    return None


def grid_scans(slug):
    d = os.path.join(DATA, "map_grid", slug)
    if not os.path.isdir(d):
        return []
    out = [load_json(os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".json")]
    return [s for s in out if not s.get("interrupted")]


def stats_for(c, skip_ghl):
    errors, out, flags = {}, {"client": c["slug"], "name": c["name"], "status": c.get("status")}, []
    # Google
    if c.get("gbp_location_id"):
        try:
            today = uk_today()
            days = gbp.fetch_daily(c["gbp_location_id"], today - timedelta(days=75), today)
            info = google.get_location(c["gbp_location_id"], "serviceArea")
            hides = (info.get("serviceArea") or {}).get("businessType") == "CUSTOMER_LOCATION_ONLY"
            if not days:
                raise RuntimeError("Google returned no performance data yet (new or unverified profile)")
            last = days[-1]["date"]
            s = lambda a, b: gbp.sum_range(days, a, b, hides)
            w7, p7 = s(add_days(last, -6), last), s(add_days(last, -13), add_days(last, -7))
            w30, p30 = s(add_days(last, -29), last), s(add_days(last, -59), add_days(last, -30))
            out["google"] = {"covered_to": last, "hides_address": hides,
                             "week": {k: window(w7[k], p7[k]) for k in ("calls", "websiteClicks", "directions", "views", "actions")},
                             "d30": {k: window(w30[k], p30[k]) for k in ("calls", "websiteClicks", "directions", "views", "actions")}}
            for f in (drop_flag("google-calls-down", "Google call taps", out["google"]["d30"]["calls"]),
                      drop_flag("google-actions-down", "Google profile interactions", out["google"]["d30"]["actions"])):
                f and flags.append(f)
        except Exception as e:
            errors["google"] = redact(str(e))[:160]
    # GHL
    loc = c.get("ghl_location_id")
    if loc and not skip_ghl:
        if not token_for(loc):
            errors["ghl"] = "no token for this client"
        else:
            try:
                to = add_days(uk_today().isoformat(), -1)
                frm = add_days(to, -59)
                d, counts, limits = ghl_activity.collect(Ghl(loc), loc, frm, to)
                def tot(a, b, key):
                    return sum(v[key] for k, v in d.items() if a <= k <= b)
                def leads(a, b):
                    return tot(a, b, "inbound_enquiries") + tot(a, b, "form_fills")
                n30a, n30b, p30a, p30b = add_days(to, -29), to, frm, add_days(to, -30)
                n7a, p7a, p7b = add_days(to, -6), add_days(to, -13), add_days(to, -7)
                g = {"to": to, "limits_hit": limits,
                     "d30": {"calls": window(tot(n30a, n30b, "inbound_calls"), tot(p30a, p30b, "inbound_calls")),
                             "leads": window(leads(n30a, n30b), leads(p30a, p30b)),
                             "missed": tot(n30a, n30b, "missed_calls"), "texted": tot(n30a, n30b, "missed_calls_texted"),
                             "chats": tot(n30a, n30b, "agent_enquiries")},
                     "week": {"calls": window(tot(n7a, to, "inbound_calls"), tot(p7a, p7b, "inbound_calls")),
                              "leads": window(leads(n7a, to), leads(p7a, p7b))}}
                missed_not = sum(max(0, v["missed_calls"] - v["missed_calls_texted"]) for k, v in d.items() if k >= n30a)
                g["d30"]["missed_not_texted"] = missed_not
                out["ghl"] = g
                if c.get("status") != "setting_up":
                    for f in (drop_flag("calls-down", "Calls to the business line", g["d30"]["calls"]), drop_flag("leads-down", "New leads", g["d30"]["leads"])):
                        f and flags.append(f)
                if g["d30"]["texted"] > 0 and missed_not > 0:
                    flags.append({"kind": "missed-not-texted", "severity": "watch",
                                  "detail": f"{missed_not} missed {'call was' if missed_not == 1 else 'calls were'}n't texted back. Check missed-call text-back is on in their GHL."})
            except Exception as e:
                errors["ghl"] = redact(str(e))[:160]
    # Reviews
    if c.get("gbp_location_id"):
        try:
            raw, total, avg = gbp.list_reviews(c["gbp_account_id"], c["gbp_location_id"])
            wk = add_days(uk_today().isoformat(), -7)
            unrep = len([r for r in raw if not r.get("reviewReply")])
            out["reviews"] = {"total": total if total is not None else len(raw), "rating": round(avg, 1) if avg else None,
                              "new_week": len([r for r in raw if (r.get("createTime") or "")[:10] >= wk]), "unreplied": unrep}
            if unrep:
                flags.append({"kind": "unreplied", "severity": "watch", "detail": f"{unrep} {'review' if unrep == 1 else 'reviews'} without a reply."})
        except Exception as e:
            errors["reviews"] = redact(str(e))[:160]
    # Map (from files, no scan)
    scans = grid_scans(c["slug"])
    if scans:
        last = scans[-1]
        prev = next((s for s in reversed(scans[:-1]) if s["keyword"] == last["keyword"]), None)
        share = lambda s: s["summary"]["top3"] / s["summary"]["points"] * 100
        out["map"] = {"keyword": last["keyword"], "scanned_on": last["scanned_on"], "top3": last["summary"]["top3"],
                      "points": last["summary"]["points"], "errors": last["summary"]["by_source"]["error"],
                      "before": {"top3": prev["summary"]["top3"], "scanned_on": prev["scanned_on"]} if prev else None}
        if prev and share(prev) - share(last) >= MAP_SLIP and c.get("status") != "setting_up":
            flags.append({"kind": "map-slipped", "severity": "watch", "detail": f"Map top 3 at {last['summary']['top3']} of {last['summary']['points']}, down from {prev['summary']['top3']}."})
        days_since = (uk_today() - __import__('datetime').date.fromisoformat(last["scanned_on"])).days
        out["map"]["days_since_scan"] = days_since
    else:
        out["map"] = None
    if errors:
        flags.insert(0, {"kind": "source-broken", "severity": "critical", "detail": ". ".join(f"{k}: {v}" for k, v in errors.items())})
    out["source_errors"], out["flags"] = errors, flags
    return out


def line(r):
    bits = []
    g = r.get("google")
    if g:
        w = g["week"]
        bits.append(f"Google wk: taps {w['calls']['now']} (was {w['calls']['before']}), web {w['websiteClicks']['now']}, views {w['views']['now']}")
    h = r.get("ghl")
    if h:
        bits.append(f"line wk: calls {h['week']['calls']['now']} (was {h['week']['calls']['before']}), leads {h['week']['leads']['now']}")
    rv = r.get("reviews")
    if rv:
        bits.append(f"reviews {rv['total']} (+{rv['new_week']} wk)")
    m = r.get("map")
    if m:
        bits.append(f"map {m['top3']}/{m['points']} ({m['days_since_scan']}d ago)")
    return f"{r['name']}: " + "; ".join(bits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--skip-ghl", action="store_true")
    a = ap.parse_args()
    cs = [clients.get(a.client)] if a.client else clients.active()
    rows = []
    for c in cs:
        r = stats_for(c, a.skip_ghl)
        save_json("client_stats", c["slug"], r)
        rows.append(r)
    # _all only for a full run, so checks never mistake a one-client run for the whole book
    path = save_json("client_stats", "_all", {"clients": rows}) if not a.client else "data/client_stats/" + cs[0]["slug"]
    for r in rows:
        print(line(r))
        for f in r["flags"]:
            print(f"   {'!!' if f['severity'] == 'critical' else '- '} {f['detail']}")
    print(f"saved {path}")


if __name__ == "__main__":
    main()
