#!/usr/bin/env python3
"""Monthly client report: assembles gbp_performance + map_grid + gbp_reviews (+ ghl_activity) JSON
for one billing month. Port of Groundwork buildMonthlyReport (fixed rules, no AI rewrite).

Rules kept exactly: billing month anchored on the Stripe renewal day (current_period_end; none = 1st);
period cut at the last day Google reported; compared with the SAME NUMBER OF DAYS of the previous
cycle; default cycle = the one containing the last data day unless it has < 7 days, then the one before;
directions zeroed in every month when the address is hidden; "since you started" counts from
started_on (joined after the 15th = next month); before-average = up to 6 months before started_on;
highlights (one per theme, with floors), summary sentence, focus notes (max 3, no-reviews first),
map standing (green %, gained towns vs a scan >= 14 days older, rival + review goal).
VANTIVE additions: business-line (GHL) section when ghl_activity covers the period; if Google
figures are unavailable the report still builds and says so.

Inputs default to the newest file in data/<script>/<slug>/. Makes NO API calls.
Usage:
  venv/bin/python scripts/monthly_report.py --client daz-roofing [--month 2026-11-30]
      [--perf F] [--grid F] [--reviews F] [--ghl F] [--no-png] [--no-save]
Outputs (data/monthly_report/<slug>/): <date>.json, <date>.html (self-contained), <date>.png, and the
draft SMS paragraph + fortnightly update text inside the JSON. Nothing is sent.
"""
import argparse
import base64
import html
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, report as R  # noqa: E402
from lib.common import (DATA, UK, add_days, days_inclusive, die, latest_json, load_json, save_json,  # noqa: E402
                        sibling_path, uk_today)
from lib.cycle import cycle_containing, cycle_label, cycles_between, previous_cycle  # noqa: E402


def pick(path, script, slug):
    p = path or latest_json(script, slug)
    return (load_json(p), p) if p and os.path.exists(p) else (None, None)


def older_scan(slug, current, min_days):
    d = os.path.join(DATA, "map_grid", slug)
    if not current or not os.path.isdir(d):
        return None
    now = date.fromisoformat(current["scanned_on"])
    best = None
    for f in sorted(os.listdir(d)):
        if not f.endswith(".json"):
            continue
        s = load_json(os.path.join(d, f))
        if s.get("keyword") != current.get("keyword") or s.get("interrupted"):
            continue
        if (now - date.fromisoformat(s["scanned_on"])).days >= min_days:
            best = s
    return best


def build(c, perf, grid, rev, ghl, month_key):
    hides = perf["hides_address"] if perf else bool(c.get("hides_address"))
    anchor = int(c["current_period_end"][8:10]) if c.get("current_period_end") else 1
    yesterday = add_days(uk_today().isoformat(), -1)
    last_data = perf["covered_to"] if perf else yesterday
    started = c.get("started_on") or None
    cycles = cycles_between(started or add_days(last_data, -365), last_data, anchor)
    current = cycle_containing(last_data, anchor)
    default = current if days_inclusive(current["start"], last_data) >= 7 or len(cycles) < 2 else cycles[1]
    cycle = next((x for x in cycles if x["start"] == month_key), default)
    period_to = min(cycle["end"], last_data)
    partial = period_to < cycle["end"]
    length = days_inclusive(cycle["start"], period_to)
    prev = previous_cycle(cycle, anchor)
    prev_to = min(add_days(prev["start"], length - 1), prev["end"])

    google_ok = bool(perf and perf.get("daily"))
    all_m = [dict(m) for m in (perf.get("monthly") or [])] if perf else []
    if google_ok:
        cur = R.range_metrics(perf["daily"], cycle["start"], period_to, hides)
        prv = R.range_metrics(perf["daily"], prev["start"], prev_to, hides)
        prv = prv if prv["days"] > 0 else None
    else:
        cur, prv = {"calls": 0, "websiteClicks": 0, "directions": 0, "searchViews": 0, "mapViews": 0, "actions": 0, "days": 0}, None
    start_key = f"{started[:7]}-01" if started else None
    count_from = (R.next_month(start_key) if int(started[8:10]) > 15 else start_key) if started else None
    chosen = next((m for m in all_m if m["month"][:7] == period_to[:7]), all_m[-1] if all_m else {"month": period_to[:7] + "-01"})
    since = [m for m in all_m if count_from and count_from <= m["month"] <= chosen["month"]]
    before = [m for m in all_m if start_key and m["month"] < start_key][-6:]
    since_leads = {"calls": sum(m["calls"] for m in since), "websiteClicks": sum(m["websiteClicks"] for m in since),
                   "directions": sum(m["directions"] for m in since), "total": sum(m["actions"] for m in since)}
    before_avg = sum(m["actions"] for m in before) / len(before) if before else None

    # reviews: billing month, through the day after cycle end (real time)
    m_start, m_end = cycle["start"], add_days(cycle["end"], 1)
    rl = (rev or {}).get("reviews") or []
    new = [x for x in rl if m_start <= x["posted_at"] < m_end]
    pool = [x for x in rl if x["rating"] >= 4 and 40 <= len(x["body"]) <= 400 and x["posted_at"] < m_end]
    pool.sort(key=lambda x: (x["posted_at"] >= m_start, x["rating"], x["posted_at"]), reverse=True)
    reviews = {"total": (rev or {}).get("total") or 0, "rating": (rev or {}).get("rating"),
               "newThisMonth": len(new), "newFiveStar": len([x for x in new if x["rating"] == 5]),
               "repliedThisMonth": len([x for x in rl if x.get("replied_at") and m_start <= x["replied_at"] < m_end]),
               "featured": ({"author": pool[0]["author"], "body": pool[0]["body"], "rating": pool[0]["rating"], "postedAt": pool[0]["posted_at"]} if pool else None),
               "available": rev is not None}

    leads = {"calls": cur["calls"], "websiteClicks": cur["websiteClicks"], "directions": cur["directions"], "total": cur["actions"]}
    previous = {"calls": prv["calls"], "websiteClicks": prv["websiteClicks"], "directions": prv["directions"], "total": prv["actions"]} if prv else None
    term = grid["keyword"] if grid else None
    rankings = None
    if grid:
        s = grid["summary"]
        rankings = {"term": term, "found": s["found"], "top3": s["top3"], "points": s["points"], "scanned_on": grid["scanned_on"]}
    r = {
        "client": {"slug": c["slug"], "name": c["name"], "city": c.get("town"), "trade": (c.get("trade") or "").lower() or None, "startedOn": started},
        "month": {"key": cycle["start"], "label": cycle_label(cycle["start"], cycle["end"]), "short": "this month", "complete": not partial,
                  "coveredTo": period_to, "previousLabel": "the same days last month" if partial else "last month"},
        "months": [{"key": x["start"], "label": cycle_label(x["start"], x["end"])} for x in cycles],
        "google": {"available": google_ok, "reason": None if google_ok else "Google profile figures unavailable (no gbp_performance file or the API refused access)"},
        "leads": leads, "previous": previous,
        "sinceStart": {"leads": since_leads, "months": len(since), "since": count_from} if count_from and since else None,
        "beforeAverage": before_avg,
        "estimatedValuePence": round(leads["calls"] * R.CALL_CLOSE_RATE * c["avg_job_value_pence"]) if c.get("avg_job_value_pence") and leads["calls"] > 0 else None,
        "views": {"search": cur["searchViews"], "maps": cur["mapViews"], "total": cur["searchViews"] + cur["mapViews"],
                  "previousTotal": prv["searchViews"] + prv["mapViews"] if prv else None},
        "trend": [{"key": m["month"][:7], "short": R.month_label(m["month"], "short"), "total": m["actions"], "calls": m["calls"],
                   "websiteClicks": m["websiteClicks"], "isStart": m["month"] == start_key} for m in all_m if m["month"] <= chosen["month"]][-12:],
        "reviews": reviews, "hidesAddress": hides,
        "period": {"from": cycle["start"], "to": period_to, "partial": partial, "previousFrom": prev["start"], "previousTo": prev_to,
                   "joinedInMonth": started if started and cycle["start"] < started <= period_to else None},
        "progress": R.progress_for(all_m, start_key, count_from, chosen["month"]) if all_m else {"mode": "none"},
        "rankings": rankings,
    }
    r["highlights"] = R.choose_highlights(r) if google_ok else [h for h in R.choose_highlights(r) if h["theme"] == "reviews"]
    r["explain"] = R.explain_figures(r)
    r["focus"] = R.choose_focus(r, all_m)
    earlier = None
    if grid:
        bscan = older_scan(c["slug"], grid, 14)
        earlier = bscan
        r["maps"] = R.map_standing(grid["territory"], bscan["territory"] if bscan else None, reviews["total"], bool(c.get("show_competitor_names")))
        terr = grid["territory"]
        winning = [t["town"] for t in terr["towns"] if t["state"] == "winning"]
        nxt = [t["town"] for t in terr["targets"][:3]]
        if (winning or any(t["found"] > 0 for t in terr["towns"])) and nxt and len(r["focus"]) < 4:
            r["focus"].append({"title": "Reaching more of the map",
                               "body": f"{f'You are already a top 3 pick in {R.lst(winning[:3])}. ' if winning else ''}Next we are working on {R.lst(nxt)}, the nearest areas where you are close. Posts, reviews and your website pages will mention them, which is what helps Google show you there."})
    else:
        r["maps"] = None
    # business line (GHL) for the same period, if covered
    r["businessLine"] = None
    if ghl and ghl["from"] <= cycle["start"] and ghl["to"] >= min(period_to, ghl["to"]):
        to = min(period_to if google_ok else min(cycle["end"], yesterday), ghl["to"])
        days = {k: v for k, v in ghl["days"].items() if cycle["start"] <= k <= to}
        keys = ["inbound_enquiries", "inbound_calls", "missed_calls", "missed_calls_texted", "form_fills", "agent_enquiries"]
        tot = {k: sum(v[k] for v in days.values()) for k in keys}
        plen = days_inclusive(cycle["start"], to)
        pdays = {k: v for k, v in ghl["days"].items() if prev["start"] <= k <= min(add_days(prev["start"], plen - 1), prev["end"])}
        ptot = {k: sum(v[k] for v in pdays.values()) for k in keys} if len(pdays) == plen else None
        r["businessLine"] = {"from": cycle["start"], "to": to, "totals": tot, "previous": ptot,
                             "label": "calls and enquiries to your business line (GHL), separate from Google call taps"}
    if google_ok:
        r["summary"] = R.summarise(r)
    else:
        bl = (r["businessLine"] or {}).get("totals")
        if bl and (bl["inbound_enquiries"] + bl["form_fills"]) > 0:
            n = bl["inbound_enquiries"] + bl["form_fills"]
            r["summary"] = f"{n} {'person' if n == 1 else 'people'} got in touch through your business line this month" + \
                (f", including {bl['inbound_calls']} calls" if bl["inbound_calls"] >= 3 else "") + "." + \
                (f" You also picked up {reviews['newFiveStar']} new 5-star {'review' if reviews['newFiveStar'] == 1 else 'reviews'}." if reviews["newFiveStar"] else "")
        else:
            r["summary"] = "Your Google profile is set up and active. Results usually build over the first few months, and we will keep adding to it."
    # SMS paragraph
    facts = {"area": c.get("town"), "reviews": reviews["total"] if rev else None, "ranking": None, "goal": (rev or {}).get("goal")}
    if grid:
        latest = [{"keyword": grid["keyword"], "positions": [x["position"] for x in grid["cells"]]}]
        sms_prev = older_scan(c["slug"], grid, 7)
        prev_k = [{"keyword": sms_prev["keyword"], "positions": [x["position"] for x in sms_prev["cells"]]}] if sms_prev else None
        facts["ranking"] = R.ranking_from(latest, prev_k)
    para = R.summary_paragraph(facts)
    first = c.get("first_name") or None
    sms = "\n\n".join(x for x in [f"Hi {first}," if first else "Hi,", f"Your VANTIVE report for {r['month']['label']} is ready: [REPORT LINK]", para, "The Vantive Team"] if x)
    two_weeks = add_days(uk_today().isoformat(), -14)
    upd = R.compose_update(first, 0, len([x for x in rl if x["posted_at"] >= two_weeks]), reviews["total"] or None, 0,
                           (facts["ranking"] or {}).get("position"), ((rev or {}).get("goal") or {}).get("target"))
    r["sms"] = {"paragraph": para, "draft": sms, "facts": facts}
    r["fortnightly_update_draft"] = upd + "\n\nThe Vantive Team"
    return r


# ---------------------------------------------------------------- HTML
CSS = """
*{box-sizing:border-box}body{margin:0;background:#f1f5f9;font-family:Inter,'Segoe UI',Helvetica,Arial,sans-serif;color:#0f172a}
.wrap{max-width:860px;margin:0 auto;padding:28px 20px 40px}
.hero{background:linear-gradient(135deg,#0f172a 0%,#1e293b 60%,#064e3b 100%);color:#fff;border-radius:24px;padding:32px 34px}
.brand{font-weight:800;letter-spacing:.18em;font-size:13px;color:#6ee7b7}
.hero h1{margin:14px 0 4px;font-size:32px;line-height:1.15}.hero .period{color:#cbd5e1;font-size:15px}
.hero .summary{margin-top:18px;font-size:19px;line-height:1.5;color:#f8fafc;max-width:680px}
.hl{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;margin:18px 0}
.card{background:#fff;border-radius:18px;padding:20px 22px;box-shadow:0 1px 2px rgba(15,23,42,.06),0 6px 24px rgba(15,23,42,.05)}
.hlc .v{font-size:34px;font-weight:800;color:#059669}.hlc .l{color:#475569;font-size:14px;margin-top:4px;line-height:1.35}
h2{font-size:20px;margin:30px 4px 12px}.sub{color:#64748b;font-size:13px;margin:-6px 4px 12px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.stat .n{font-size:28px;font-weight:800}.stat .k{color:#475569;font-size:13px;margin-top:2px}.stat .p{color:#94a3b8;font-size:12px;margin-top:6px}
.up{color:#059669;font-weight:700}.ex{color:#475569;font-size:14px;line-height:1.5;margin:12px 2px 0}
.mapimg{width:100%;border-radius:14px;display:block}.goal{display:flex;gap:16px;align-items:center;background:#ecfdf5;border-radius:16px;padding:16px 18px;margin-top:14px}
.goal .big{font-size:36px;font-weight:800;color:#047857;min-width:70px;text-align:center}.goal p{margin:0;color:#065f46;line-height:1.45}
ul.c{margin:12px 0 0;padding-left:18px;color:#334155;line-height:1.55}
.quote{font-size:17px;line-height:1.55;color:#1e293b;border-left:4px solid #10b981;padding:4px 0 4px 16px;margin-top:14px}
.stars{color:#f59e0b;letter-spacing:2px}.focus .t{font-weight:700;margin-bottom:4px}.focus p{margin:0;color:#475569;line-height:1.5}
.focus+.focus{margin-top:12px}.note{background:#fff7ed;color:#9a3412;border-radius:14px;padding:14px 16px;font-size:14px}
.foot{color:#94a3b8;font-size:12px;text-align:center;margin-top:30px;line-height:1.6}
.bars{display:flex;align-items:flex-end;gap:8px;height:150px;margin-top:10px}.bar{flex:1;text-align:center;font-size:11px;color:#64748b}
.bar div{background:#a7f3d0;border-radius:6px 6px 0 0;margin:0 auto 6px;width:100%}.bar.cur div{background:#10b981}.bar.st div{background:#6ee7b7;outline:2px dashed #047857}
"""


def esc(s):
    return html.escape(str(s)) if s is not None else ""


def ch(now, before, label):
    if before is None:
        return ""
    if now > before:
        return f'<div class="p"><span class="up">up from {before:,}</span> {esc(label)}</div>'
    return f'<div class="p">{before:,} {esc(label)}</div>'


def render_html(c, r, grid_png):
    lab = r["month"]["previousLabel"]
    h = [f"<!doctype html><html lang='en-GB'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>{esc(c['name'])} · VANTIVE report · {esc(r['month']['label'])}</title><style>{CSS}</style></head><body><div class='wrap'>"]
    period = f"{r['month']['label']}" + (f" · figures to {date.fromisoformat(r['month']['coveredTo']).strftime('%-d %b')}" if r["period"]["partial"] else "")
    h.append(f"<div class='hero'><div class='brand'>VANTIVE · MONTHLY REPORT</div><h1>{esc(c['name'])}</h1><div class='period'>{esc(period)}</div>"
             f"<div class='summary'>{esc(r['summary'])}</div></div>")
    if r["highlights"]:
        h.append("<div class='hl'>" + "".join(f"<div class='card hlc'><div class='v'>{esc(x['value'])}</div><div class='l'>{esc(x['label'])}</div></div>" for x in r["highlights"][:3]) + "</div>")
    # Google
    h.append("<h2>Your Google profile</h2>")
    if r["google"]["available"]:
        L, P = r["leads"], r["previous"]
        h.append(f"<div class='sub'>Compared with {esc(lab)}. Calls here are taps on 'Call' on your Google listing.</div><div class='card'><div class='stats'>")
        items = [("Google call taps", L["calls"], P and P["calls"]), ("Website visits", L["websiteClicks"], P and P["websiteClicks"])]
        if not r["hidesAddress"]:
            items.append(("Directions", L["directions"], P and P["directions"]))
        items.append(("Times you came up", r["views"]["total"], r["views"]["previousTotal"]))
        for k, n, b in items:
            h.append(f"<div class='stat'><div class='n'>{n:,}</div><div class='k'>{esc(k)}</div>{ch(n, b, lab)}</div>")
        h.append("</div>")
        ex = [r["explain"].get(k) for k in ("calls", "clicks", "views", "address") if r["explain"].get(k)]
        if ex:
            h.append("".join(f"<p class='ex'>{esc(e)}</p>" for e in ex[:3]))
        if r["sinceStart"] and r["sinceStart"]["months"] > 1:
            h.append(f"<p class='ex'><b>Since you started:</b> {r['sinceStart']['leads']['total']:,} profile interactions over {r['sinceStart']['months']} months.</p>")
        h.append("</div>")
        if len(r["trend"]) >= 3:
            mx = max(t["total"] for t in r["trend"]) or 1
            bars = "".join(f"<div class='bar{' cur' if i == len(r['trend']) - 1 else ''}{' st' if t['isStart'] else ''}'><div style='height:{max(4, round(110 * t['total'] / mx))}px'></div>{esc(t['short'])}<br>{t['total']}</div>"
                           for i, t in enumerate(r["trend"]))
            h.append(f"<div class='card' style='margin-top:12px'><div class='k' style='font-weight:700'>Profile interactions by month</div><div class='bars'>{bars}</div>"
                     f"<div class='sub' style='margin:8px 0 0'>Calls + website visits{'' if r['hidesAddress'] else ' + directions'}. Dashed = the month you started. The last month may still be filling in.</div></div>")
    else:
        h.append(f"<div class='note'>Google hasn't shared this profile's figures with us for this period, so they are left out rather than shown as zero.</div>")
    # Business line
    bl = r.get("businessLine")
    if bl:
        t, p = bl["totals"], bl["previous"]
        h.append(f"<h2>Calls and enquiries to your business line</h2><div class='sub'>Your VANTIVE number and website, {date.fromisoformat(bl['from']).strftime('%-d %b')} to {date.fromisoformat(bl['to']).strftime('%-d %b')}. Separate from Google call taps.</div><div class='card'><div class='stats'>")
        for k, key in (("Enquiries", "inbound_enquiries"), ("Calls", "inbound_calls"), ("Website forms", "form_fills"), ("Website chats", "agent_enquiries")):
            h.append(f"<div class='stat'><div class='n'>{t[key]}</div><div class='k'>{k}</div>{ch(t[key], p[key] if p else None, lab) if p else ''}</div>")
        h.append("</div>")
        if t["missed_calls"]:
            h.append(f"<p class='ex'>{t['missed_calls']} {'call was' if t['missed_calls'] == 1 else 'calls were'} missed, and {t['missed_calls_texted']} of those callers got an automatic text straight back so the job wasn't lost.</p>")
        h.append("</div>")
    # Map
    if r["maps"] or grid_png:
        m = r["maps"]
        h.append(f"<h2>Where you show on Google Maps</h2><div class='sub'>Searching \"{esc(r['rankings']['term'])}\" from 49 points around {esc(c.get('town'))}, checked {date.fromisoformat(r['rankings']['scanned_on']).strftime('%-d %b')}.</div><div class='card'>")
        if grid_png:
            b64 = base64.b64encode(open(grid_png, "rb").read()).decode()
            h.append(f"<img class='mapimg' alt='Map of where you show on Google' src='data:image/png;base64,{b64}'>")
        if m and m["comments"]:
            h.append("<ul class='c'>" + "".join(f"<li>{esc(x)}</li>" for x in m["comments"]) + "</ul>")
        if m and m["goal"] and m["goal"]["need"] > 0:
            h.append(f"<div class='goal'><div class='big'>{m['goal']['target']}</div><p><b>Your reviews goal.</b> The businesses Google regularly puts in the top 3 here have {R.lst([str(x) for x in m['goal']['topThreeReviews']])} reviews. "
                     f"{m['goal']['need']} more gets you level with the nearest, and reviews are the part you control most.</p></div>")
        h.append("</div>")
    # Reviews
    rv = r["reviews"]
    if rv["available"]:
        h.append(f"<h2>Reviews</h2><div class='card'><div class='stats'><div class='stat'><div class='n'>{(f"{rv['rating']:.1f}" if rv['rating'] else '-')}<span class='stars'> ★</span></div><div class='k'>average rating</div></div>"
                 f"<div class='stat'><div class='n'>{rv['total']}</div><div class='k'>Google reviews</div></div><div class='stat'><div class='n'>{rv['newThisMonth']}</div><div class='k'>new this month</div></div></div>")
        if r["explain"].get("reviews"):
            h.append(f"<p class='ex'>{esc(r['explain']['reviews'])}</p>")
        f = rv["featured"]
        if f:
            h.append(f"<div class='quote'>“{esc(f['body'])}”<div class='sub' style='margin:6px 0 0'>{esc(f['author'] or 'A customer')} · <span class='stars'>{'★' * f['rating']}</span></div></div>")
        h.append("</div>")
    if r["focus"]:
        h.append("<h2>What we're working on next</h2><div class='card'>" + "".join(f"<div class='focus'><div class='t'>{esc(x['title'])}</div><p>{esc(x['body'])}</p></div>" for x in r["focus"]) + "</div>")
    h.append(f"<div class='foot'>Prepared by VANTIVE for {esc(c['name'])}. Google figures come from your Google Business Profile and lag by about three days.<br>Questions? Just reply to our text. · The Vantive Team</div></div></body></html>")
    return "".join(h)


def screenshot(html_path, png_path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        pg = b.new_page(viewport={"width": 900, "height": 1200}, device_scale_factor=2)
        pg.goto("file://" + html_path)
        pg.wait_for_timeout(300)
        pg.screenshot(path=png_path, full_page=True)
        b.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True)
    ap.add_argument("--month", help="billing cycle start YYYY-MM-DD (default: Groundwork's default cycle)")
    for k in ("perf", "grid", "reviews", "ghl"):
        ap.add_argument(f"--{k}")
    ap.add_argument("--no-png", action="store_true")
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    c = clients.get(a.client)
    perf, pp = pick(a.perf, "gbp_performance", c["slug"])
    if perf and not perf.get("monthly"):
        print("  note: gbp_performance file has no --history-months; trend/since-start limited")
    grid, gp = pick(a.grid, "map_grid", c["slug"])
    rev, rp = pick(a.reviews, "gbp_reviews", c["slug"])
    ghl, hp = pick(a.ghl, "ghl_activity", c["slug"])
    r = build(c, perf, grid, rev, ghl, a.month)
    r["inputs"] = {"gbp_performance": pp, "map_grid": gp, "gbp_reviews": rp, "ghl_activity": hp}
    if a.no_save:
        print(r["summary"])
        return
    path = save_json("monthly_report", c["slug"], {"client": c["slug"], "report": r})
    grid_png = sibling_path(gp, "png") if gp and os.path.exists(sibling_path(gp, "png")) else None
    hpath = sibling_path(path, "html")
    with open(hpath, "w") as f:
        f.write(render_html(c, r, grid_png))
    png = None
    if not a.no_png:
        try:
            png = sibling_path(path, "png")
            screenshot(hpath, png)
        except Exception as e:
            png = None
            print(f"  png failed: {type(e).__name__}: {str(e)[:120]}")
    L, P = r["leads"], r["previous"]
    print(f"{c['name']}: report {r['month']['label']} (figures {r['period']['from']} to {r['period']['to']}{', part month' if r['period']['partial'] else ''})")
    print(f"  {r['summary']}")
    if r["google"]["available"]:
        print(f"  Google: interactions {L['total']} (vs {P['total'] if P else '-'} {r['month']['previousLabel']}), call taps {L['calls']}, web {L['websiteClicks']}, views {r['views']['total']}")
    else:
        print("  Google: figures unavailable (left out, not zero)")
    if r["businessLine"]:
        t = r["businessLine"]["totals"]
        print(f"  Business line: {t['inbound_enquiries']} enquiries, {t['inbound_calls']} calls ({t['missed_calls']} missed, {t['missed_calls_texted']} texted back), {t['form_fills']} forms")
    if r["maps"]:
        print(f"  Map: top 3 across {r['maps']['greenPct']}% of the area" + (f"; goal {r['maps']['goal']['target']} reviews" if r["maps"]["goal"] else ""))
    print(f"  Reviews: {r['reviews']['total']} at {r['reviews']['rating']}, {r['reviews']['newThisMonth']} new; highlights {len(r['highlights'])}, focus {len(r['focus'])}")
    print(f"  SMS draft ready in JSON (report.sms.draft); nothing sent")
    print(f"  saved {path}\n  html {hpath}" + (f"\n  png {png}" if png else ""))


if __name__ == "__main__":
    main()
