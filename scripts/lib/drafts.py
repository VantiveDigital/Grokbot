"""Call brief and client drafts from one client record. Text only, nothing is sent.

Client drafts use fixed wording over verified figures. Billing, churn, internal faults
and unresolved classifications never appear in them.
"""
from datetime import date


def day(iso):
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {d.strftime('%b')}"


def review_target(reviews):
    """A milestone, not a ranking promise. Same staging as Groundwork's text-summary.ts."""
    have, third = reviews.get("total"), reviews.get("third_place_typical")
    if have is None or not third or third < 5:
        return None
    full = -(-third // 5) * 5
    if full - have > 30:
        first = -(-max(have + 10, 25) // 5) * 5
        full = min(first, full)
    return full if full > have else None


def map_line(m, area):
    now, before = m["now"], m["before"]
    if not now:
        return None
    line = f"'{m['term']}': showing at {now['found']} of {now['valid']} spots around {area} on {day(m['scanned'])}"
    if before:
        line += f" ({before['found']} of {before['valid']} on {day(m['baseline'])})"
    return line + f", top 3 at {now['top3']}."


def best_map(maps):
    """One selected example: the biggest honest gain, else the first compared term."""
    usable = [m for m in maps if m["now"]]
    gain = lambda m: (m["now"]["found"] - m["before"]["found"]) if m["before"] else 0
    return max(usable, key=gain) if usable else None


def call_brief(r, first_name):
    if r["held"]:
        return f"# {r['name']}: HELD\n\n{r['issues'][0]['summary']}\n"
    e, c, lines = r["enquiries"], r["calendar"], [f"# Call brief: {r['name']} ({first_name})", ""]
    lines += [f"**Next action:** {r['next_action']}", ""]
    money = r["billing"]
    if money.get("period_end"):
        lines.append(f"- Billing: {money.get('status')}, £{money.get('amount', 0) / 100:.0f} on {day(money['period_end'])}. Not collected until Stripe shows it.")
    if e:
        t = e["totals"]
        lines.append(f"- Demand: {t['genuine']} confirmed job enquiries{' (not all reviewed)' if e['not_reviewed'] else ''}. {t['raw']} inbound events from {e['unique_contacts']} contacts: {t['other']} sales, spam or personal, {t['uncertain']} uncertain, {t['repeat']} repeats.")
    else:
        lines.append("- Demand: unknown (GHL not readable).")
    h = r["call_handling"]
    if h:
        lines.append(f"- Missed calls: {h['missed']}, {len(h['unrecovered'])} with no text or callback in 2 hours.")
    for m in r["maps"]:
        if line := map_line(m, r["identity"].get("town", "the area")):
            lines.append(f"- Map {line}")
    rv = r["reviews"]
    if rv.get("total") is not None:
        lines.append(f"- Reviews: {rv['total']}, {rv.get('unreplied', 0)} unanswered. Review requests sent from the app: {rv.get('requests_sent', 'unknown')}.")
    d = r["delivery"]
    lines.append(f"- Report: sent {d['sent'] or 'never (no record)'}, viewed {d['viewed'] or 'no view recorded'}. Groundwork send date {c.get('groundwork_send', 'unknown')}.")
    for p in r["promises"]:
        lines.append(f"- Promise ({p.get('source')}): {p['what']}, due {p.get('due', 'no date')}. Delivery unconfirmed.")
    if r["work_done"]:
        lines.append("- Done for them: " + "; ".join(r["work_done"]) + ".")
    lines += ["", "## Flags"] + [f"- [{i['priority']}] {i['summary']}" for i in r["issues"]]
    lines += ["", "## Ask", "- Which calls were customers, and did any become a job?",
              "- What work do you most want more of?"]
    return "\n".join(lines) + "\n"


def draft_blockers(r):
    """Reasons a client draft must not go out as it stands."""
    stop = [i["summary"] for i in r["issues"] if i["type"] in ("unsupported_claims", "enquiry_route_broken")]
    return stop + [b for b in r["calendar"]["blocked"] if b != "under 28 days live on the send date"]


def monthly_draft(r, first_name):
    """Returns (text, blockers). A blocker means do not send without fixing it."""
    if r["held"]:
        return None, ["identity held"]
    blockers = draft_blockers(r)
    area = r["identity"].get("town", "your area")
    lines = [f"Hi {first_name}, here is where your Google setup is up to."]
    e = r["enquiries"]
    if e and e["totals"]["genuine"]:
        lines.append(f"Job enquiries on your VANTIVE number: {e['totals']['genuine']}.")
    elif e and e["totals"]["raw"]:
        note = "Calls and messages have started coming in on your VANTIVE number."
        if not e["not_reviewed"]:
            note += " So far we can't confirm any of them as customers"
            note += ", and several were people selling to you." if e["sales_events"] >= 3 else "."
        lines.append(note)
    if m := best_map(r["maps"]):
        now, before = m["now"], m["before"]
        text = f"For '{m['term']}' you show on Google Maps at {now['found']} of {now['valid']} spots we check around {area}"
        if before and before["found"] < now["found"]:
            text += f", up from {before['found']} on {day(m['baseline'])}"
        if now["top3"]:
            text += f". You're in the top 3 at {now['top3']} of those spots, and that's what we're working to grow."
        else:
            text += ". You're not in the top 3 for it yet, which is what we're working towards."
        lines.append(text)
    rv = r["reviews"]
    if rv.get("total") is not None:
        lines.append(f"You're on {rv['total']} Google reviews" + (" and we've replied to every one." if not rv.get("unreplied") else "."))
    if r["work_done"]:
        lines.append("What we've done: " + "; ".join(r["work_done"]) + ".")
    if target := review_target(rv):
        lines.append(f"One thing from you: after each job, send a review request from the app. {target - rv['total']} more takes you to {target}. That's a milestone, not a ranking promise.")
    return "\n\n".join(lines), blockers


def fortnightly_draft(r, first_name):
    if r["held"]:
        return None, ["identity held"]
    rv = r["reviews"]
    lines = [f"Hi {first_name}, quick update from VANTIVE."]
    if (m := best_map(r["maps"])) and m["before"] and m["now"]["found"] > m["before"]["found"]:
        lines.append(f"You now show for '{m['term']}' at {m['now']['found']} of {m['now']['valid']} spots we check, up from {m['before']['found']}.")
    if rv.get("total") is not None:
        lines.append(f"Reviews: {rv['total']}.")
    if target := review_target(rv):
        lines.append(f"{target - rv['total']} more gets you to {target}. Send a request from the app after each job.")
    return " ".join(lines), draft_blockers(r)
