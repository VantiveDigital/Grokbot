"""Monthly report rules. Port of Groundwork src/lib/reports/monthly.ts + text-summary.ts + update.ts.
Fixed rules only, never AI. Same figures always give the same words."""
import calendar
import math
from datetime import date

from .common import add_days, days_inclusive, ordinal
from .cycle import cycle_containing, cycle_label, cycles_between, previous_cycle

CALL_CLOSE_RATE = 1 / 3


def lst(items):
    return "".join(items) if len(items) <= 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def month_label(month, style):
    d = date.fromisoformat(month[:7] + "-01")
    return {"long": d.strftime("%B %Y"), "short": d.strftime("%b"), "month": d.strftime("%B")}[style]


def last_day(month):
    d = date.fromisoformat(month)
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1]).isoformat()


def next_month(month):
    d = date.fromisoformat(month)
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1).isoformat()


def is_complete(m):
    return m["coveredTo"] >= last_day(m["month"])


def leads_of(m):
    return {"calls": m["calls"], "websiteClicks": m["websiteClicks"], "directions": m["directions"], "total": m["actions"]}


def range_metrics(daily, frm, to, hides):
    rows = [d for d in daily if frm <= d["date"] <= to]
    s = {k: sum(r[k] for r in rows) for k in ("calls", "websiteClicks", "directions", "searchViews", "mapViews")}
    if hides:
        s["directions"] = 0
    s["actions"] = s["calls"] + s["websiteClicks"] + s["directions"]
    s["days"] = len(rows)
    return s


def progress_for(all_m, start_key, count_from, up_to):
    complete = [m for m in all_m if is_complete(m) and m["month"] <= up_to]
    before = [m for m in complete if start_key and m["month"] < start_key][-6:]
    with_us = [m for m in complete if count_from and m["month"] >= count_from]
    avg = lambda ms: sum(m["actions"] for m in ms) / len(ms)
    if len(before) >= 2 and len(with_us) >= 1 and avg(with_us) > avg(before) * 1.05:
        return {"mode": "compare", "beforeAvg": round(avg(before)), "withAvg": round(avg(with_us)), "beforeMonths": len(before), "withMonths": len(with_us)}
    if len(with_us) >= 2:
        total, pts = 0, []
        for m in with_us:
            total += m["actions"]
            pts.append({"short": month_label(m["month"], "short"), "total": total})
        return {"mode": "running", "points": pts}
    return {"mode": "none"}


def explain_figures(r):
    e = {}
    calls, clicks = r["leads"]["calls"], r["leads"]["websiteClicks"]
    if calls > 0:
        e["calls"] = ("Someone found you on Google and rang you straight from your listing. That is a customer ready to book." if calls == 1
                      else f"{calls} people found you on Google and rang you straight from your listing. Those are customers ready to book.")
    if clicks > 0:
        e["clicks"] = f"{'One person' if clicks == 1 else f'{clicks} people'} tapped through to your website to find out more. Most are checking your work and how to get in touch before they do."
    if r["views"]["total"] > 0:
        e["views"] = f"Every time your business comes up in a search is a chance to be picked. You came up {r['views']['total']:,} times."
    rv = r["reviews"]
    if rv["newThisMonth"] > 0:
        e["reviews"] = "New reviews are one of the main things Google looks at when deciding who to show first, and the first thing most customers read."
    elif rv["rating"] is not None and rv["rating"] >= 4.5:
        e["reviews"] = "A high rating is what makes someone pick you over the business next to you in the results."
    if r["hidesAddress"]:
        e["address"] = "Your address is hidden on Google because you go to your customers, so Google does not offer directions. We count calls and website visits instead, in every month, so the comparison is fair."
    return e


def choose_focus(r, all_m):
    out = []
    city = r["client"]["city"] or "your area"
    prev = r["previous"]
    rk = r.get("rankings")
    if rk and rk["found"] == 0:
        out.append({"title": f'Getting you onto the map for "{rk["term"]}"',
                    "body": f"You are not in the top results around {city} for this search yet, which is normal for a newer profile. It is the main thing we are working on, and we will show you the map as it fills in."})
    key = r["month"]["key"]
    ly_key = f"{int(key[:4]) - 1}{key[4:7]}"
    last_year = next((m for m in all_m if m["month"][:7] == ly_key), None)
    ly_prior = all_m[all_m.index(last_year) - 1] if last_year and all_m.index(last_year) > 0 else None
    seasonal = bool(last_year and ly_prior and last_year["searchViews"] + last_year["mapViews"] < (ly_prior["searchViews"] + ly_prior["mapViews"]) * 0.9)
    v = r["views"]
    if v["previousTotal"] is not None and v["total"] < v["previousTotal"] * 0.8 and not r["period"]["partial"]:
        out.append({"title": "A seasonal dip in searches", "body": f"Fewer people searched for {r['client']['trade'] or 'your service'} this month, and the same thing happened at this time last year. It usually picks back up, and we keep your profile active so you are ready when it does."}
                   if seasonal else
                   {"title": "Getting you seen in more searches", "body": "Searches that showed your business were lower this month. Fresh photos and regular posts are what Google rewards, so we are keeping both coming."})
    if prev and r["leads"]["calls"] < prev["calls"] and r["leads"]["websiteClicks"] > 0 and not r["period"]["partial"]:
        out.append({"title": "Turning more visitors into calls", "body": "People are finding you and looking you up. The next step is getting more of them to pick up the phone, with up-to-date photos, services and replies so they feel confident ringing."})
    n = r["reviews"]["newThisMonth"]
    if n == 0:
        out.insert(0, {"title": "Getting more reviews coming in", "body": "No new reviews came in this month, and new reviews are one of the biggest things that push you up Google. The easiest win is asking every happy customer before you leave the job, and letting us know about each finished job so our review request reaches them."})
    elif n == 1:
        out.append({"title": "Keeping the reviews coming", "body": "One new review came in this month. Google favours businesses with a steady flow, so asking every happy customer before you leave the job keeps you climbing."})
    return out[:3]


def choose_highlights(r):
    cands = []
    pct = lambda now, then: round((now - then) / then * 100)
    last = r["month"]["previousLabel"]
    add = lambda score, theme, value, label: cands.append({"score": score, "theme": theme, "value": value, "label": label})
    leads, prev, before = r["leads"], r["previous"], r["beforeAverage"]
    if prev and prev["total"] >= 10 and leads["total"] > prev["total"]:
        add(100, "total", f"+{pct(leads['total'], prev['total'])}%", f"more profile interactions than {last}")
    if before is not None and before < 3 and leads["total"] >= 5:
        add(95, "total", str(leads["total"]), "profile interactions, up from almost none before we started")
    elif before is not None and before >= 3 and leads["total"] >= before * 1.5:
        add(90, "total", f"{leads['total'] / before:.1f}x", "the profile interactions you had before we started")
    if prev and prev["calls"] >= 3 and leads["calls"] > prev["calls"] * 1.1:
        add(88, "calls", f"+{pct(leads['calls'], prev['calls'])}%", f"more phone calls than {last}")
    elif leads["calls"] >= 5:
        add(80, "calls", str(leads["calls"]), "phone calls straight from Google")
    if prev and prev["websiteClicks"] >= 5 and leads["websiteClicks"] >= prev["websiteClicks"] * 1.2:
        add(85, "clicks", f"+{pct(leads['websiteClicks'], prev['websiteClicks'])}%", "more visits to your website from Google")
    elif leads["websiteClicks"] >= 20:
        add(62, "clicks", str(leads["websiteClicks"]), "visits to your website from Google")
    rv = r["reviews"]
    if rv["newFiveStar"] > 0:
        add(75, "reviews", str(rv["newFiveStar"]), "new 5-star review" if rv["newFiveStar"] == 1 else "new 5-star reviews")
    elif rv["rating"] is not None and rv["rating"] >= 4.7 and rv["total"] >= 3:
        add(60, "reviews", f"{rv['rating']:.1f}★", f"average from {rv['total']} Google reviews")
    v = r["views"]
    if v["previousTotal"] is not None and v["previousTotal"] >= 50 and v["total"] >= v["previousTotal"] * 1.2:
        add(70, "views", f"+{pct(v['total'], v['previousTotal'])}%", "more people saw you on Google")
    elif v["previousTotal"] is not None and v["previousTotal"] < 50 and v["total"] >= 50:
        add(70, "views", f"{v['total']:,}", f"people saw you on Google, up from {v['previousTotal']}")
    ss = r["sinceStart"]
    if ss and ss["months"] > 1 and ss["leads"]["total"] >= 20:
        add(65, "since", f"{ss['leads']['total']:,}", "profile interactions since you started with us")
    seen, out = set(), []
    for c in sorted(cands, key=lambda c: -c["score"]):
        if c["theme"] in seen:
            continue
        seen.add(c["theme"])
        out.append({k: c[k] for k in ("value", "label", "theme")})
    return out


def summarise(r):
    leads, prev, before, rv = r["leads"], r["previous"], r["beforeAverage"], r["reviews"]
    month = r["month"]["short"]
    calls = f", including {leads['calls']} calls" if leads["calls"] >= 3 else ""
    nr = f" You also picked up {rv['newFiveStar']} new 5-star {'review' if rv['newFiveStar'] == 1 else 'reviews'}." if rv["newFiveStar"] > 0 else ""
    if leads["total"] == 0:
        return f"Your Google profile is set up and active. Results usually build over the first few months, and we will keep adding to it.{nr}"
    if before is not None and before < 3 and leads["total"] >= 5:
        return f"A great start: {leads['total']} interactions with your profile {month}{calls}, up from almost none before we started.{nr}"
    if prev and prev["total"] >= 10 and leads["total"] > prev["total"]:
        p = round((leads["total"] - prev["total"]) / prev["total"] * 100)
        return f"A strong month: profile interactions up {p}% on {r['month']['previousLabel']}{calls}.{nr}"
    if prev and prev["websiteClicks"] >= 5 and leads["websiteClicks"] >= prev["websiteClicks"] * 1.2:
        p = round((leads["websiteClicks"] - prev["websiteClicks"]) / prev["websiteClicks"] * 100)
        return f"Website visits from Google up {p}% on {r['month']['previousLabel']}, with {leads['total']} interactions with your profile in total.{nr}"
    return f"{leads['total']} interactions with your profile {month}{calls}.{nr}"


def map_standing(now, before, your_reviews, show_names):
    """mapStanding: now/before are territory dicts (from map_grid JSON). before only if >= 14 days older."""
    if not now or not any(t["found"] > 0 for t in now["towns"]):
        return None
    counted = sum(0 if t["state"] == "no-results" else t["points"] for t in now["towns"])
    strip = lambda s: s.split(" (")[0]
    winning = [strip(t["town"]) for t in now["towns"] if t["state"] == "winning"]
    win_before = {strip(t["town"]) for t in (before or {}).get("towns", []) if t["state"] == "winning"}
    gained = [t for t in winning if t not in win_before] if before else []
    regular = [r for r in now["rivals"] if r.get("reviews") is not None and r["topThreeAt"] >= max(2, counted * 0.1)]
    ach = sorted(regular, key=lambda r: r["reviews"])[0] if regular else None
    rival = {"name": ach["name"] if show_names else None, "reviews": ach["reviews"], "rating": ach["rating"]} if ach else None
    comments, p = [], now["greenPct"]
    if before:
        bp = before["greenPct"]
        if p > bp:
            comments.append(f"You now show in Google's top 3 across {p}% of the area, up from {bp}% last month.")
        elif p == bp:
            comments.append(f"You held your place in Google's top 3 across {p}% of the area.")
        else:
            comments.append(f"You show in Google's top 3 across {p}% of the area this month, from {bp}% last month. Positions shift a little from month to month, and the work below is aimed at winning it back.")
    elif p > 0:
        comments.append(f"This is your first full map: you show in Google's top 3 across {p}% of the area.")
    else:
        spots = sum(t["found"] for t in now["towns"])
        best = min(t["best"] for t in now["towns"] if t["best"] is not None)
        comments.append(f"This is your first full map. You already come up in {spots} of the spots we check, as high as {best}th, and the next step is breaking into the top 3.")
    if gained:
        comments.append(f"New in the top 3 this month: {lst(gained[:4])}.")
    if rival:
        who = rival["name"] or "The easiest of the regular top 3 to catch"
        if your_reviews < rival["reviews"]:
            comments.append(f"{who} has {rival['reviews']} reviews to your {your_reviews}. {rival['reviews'] - your_reviews} more puts you level, and reviews are the part you control most.")
        else:
            comments.append(f"You already have more reviews than {rival['name'] or 'the easiest of the regular top 3 to catch'} ({your_reviews} to their {rival['reviews']}). What closes the rest is Google seeing you work in these areas, which is what our posts and pages for each town are for.")
    top3r = sorted(r["reviews"] for r in regular)[:3]
    nxt = next((n for n in top3r if n > your_reviews), None)
    goal = {"topThreeReviews": top3r, "target": nxt if nxt else max(top3r), "need": nxt - your_reviews if nxt else 0} if top3r else None
    kept = [c for c in comments if "reviews to your" not in c and "more reviews than" not in c]
    return {"term": now["term"], "greenPct": p, "previousGreenPct": before["greenPct"] if before else None, "gained": gained,
            "winning": winning, "rival": rival, "yourReviews": your_reviews, "goal": goal, "comments": kept}


# --- SMS paragraph (text-summary.ts) ---------------------------------------
def median(vals):
    if not vals:
        return None
    s = sorted(vals)
    m = len(s) // 2
    return s[m] if len(s) % 2 else round((s[m - 1] + s[m]) / 2)


def ranking_from(latest, previous):
    """latest/previous: list of {keyword, positions[]}."""
    if not latest:
        return None
    found = lambda k: [p for p in k["positions"] if p is not None]
    bests = [min(f) for f in (found(k) for k in latest) if f]
    top3 = len([b for b in bests if b <= 3])
    movement = None
    if previous:
        score = compared = 0
        for now in latest:
            bef = next((p for p in previous if p["keyword"] == now["keyword"]), None)
            if not bef:
                continue
            compared += 1
            fn, fb = found(now), found(bef)
            mn = sum(fn) / len(fn) if fn else None
            mb = sum(fb) / len(fb) if fb else None
            gain = len(fn) - len(fb)
            if gain >= 3 or (mn is not None and mb is not None and mb - mn >= 0.3):
                score += 1
            elif gain <= -3 or (mn is not None and mb is not None and mn - mb >= 0.3):
                score -= 1
        if compared:
            movement = "up" if score > 0 else "down" if score < 0 else "steady"
    return {"terms": len(latest), "topThree": top3, "position": median(bests), "movement": movement}


def summary_paragraph(f):
    r = f["ranking"]
    if not r and f["reviews"] is None:
        return None
    around = f" around {f['area']}" if f.get("area") else ""
    move = {"up": ", up on last month", "steady": ", holding steady", "down": ", slightly down on last month"}.get((r or {}).get("movement"), "")
    all_top3 = bool(r and r["topThree"] == r["terms"])
    rank = ""
    if r:
        if r["position"] is None:
            rank = "you're not showing in the Google Maps results for your main searches yet, which is normal for a newer profile"
        elif all_top3:
            rank = f"you're in Google's top 3 for your main searches{around}{move}"
        elif r["topThree"] > 0:
            rank = f"you're in Google's top 3 for {r['topThree']} of your {r['terms']} main searches{around}{move}"
        else:
            rank = f"you're {ordinal(r['position'])} on Google Maps for your main searches{around}{move}"
    rv = f"you're on {f['reviews']} review{'' if f['reviews'] == 1 else 's'}" if f["reviews"] is not None else ""
    parts = [f"Quick summary: {', and '.join(x for x in (rank, rv) if x)}."]
    why = "Most jobs go to the top 3 businesses Google shows"
    g = f["goal"]
    enough = g is not None and f["reviews"] is not None and f["reviews"] >= g["target"]
    if all_top3:
        parts.append(f"{why}, so that's the spot to hold. Keep the reviews coming to stay there.")
        return " ".join(parts)
    if r and r["topThree"] > 0:
        parts.append(f"{why}, so the aim is to get you there for all of them.")
        if g and not enough:
            parts.append(f"The businesses in 3rd have around {g['thirdPlaceReviews']} reviews, so our target is {g['target']}.")
    elif r:
        if g and enough:
            parts.append(f"{why}, which is why 3rd is our first goal, and you already have as many reviews as the businesses there.")
        elif g:
            parts.append(f"{why}, which is why 3rd is our first goal.")
            parts.append(f"The businesses in 3rd have around {g['thirdPlaceReviews']} reviews, so {g['target']} is our first target on the way there." if g["staged"]
                         else f"The businesses in 3rd have around {g['thirdPlaceReviews']} reviews, so our target is {g['target']}.")
        else:
            parts.append(f"{why}, which is why 3rd is our first goal.")
    if not enough:
        parts.append("Keep asking every customer for a review after each job, plus past customers and friends and family you've done work for.")
    return " ".join(parts)


def compose_update(first_name, posts, new_reviews, total_reviews, photos, position, goal, next_post=None, upload_url=None):
    """update.ts composeUpdate (fortnightly text)."""
    pl = lambda n, one, many: f"{n} {one if n == 1 else many}"
    done = []
    if posts:
        done.append(f"{pl(posts, 'Google post', 'Google posts')} went out")
    if new_reviews:
        done.append(f"{pl(new_reviews, 'new review', 'new reviews')}{f' ({total_reviews} in total)' if total_reviews else ''}")
    if photos:
        done.append(f"{pl(photos, 'of your photos', 'of your photos')} added to your profile")
    lines = [f"{'Hi ' + first_name if first_name else 'Hi'}, quick update from VANTIVE."]
    if done:
        lines.append(f"Last 2 weeks: {lst(done)}.")
    if position:
        if position <= 3:
            lines.append(f"You're typically {ordinal(position)} on Google Maps, in the top 3 where most of the calls go.")
        else:
            extra = f", and {goal} reviews is the next step" if goal and total_reviews is not None and goal > total_reviews else ""
            lines.append(f"You're typically {ordinal(position)} on Google Maps. 3rd is the goal, as the top 3 get most of the calls{extra}.")
    if next_post:
        lines.append(f"Next post goes out {next_post}.")
    if upload_url:
        lines.append(f"Got any new job photos? Add them here and we'll put them on your profile: {upload_url}")
    return " ".join(lines)
