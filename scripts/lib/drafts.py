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
    """Match the report order. Compare reach only after top-three coverage."""
    usable = [m for m in maps if m["now"]]
    def score(m):
        now, before = m["now"], m["before"] or m["now"]
        return (now["top3"] / now["valid"], now["found"] / now["valid"],
                (now["found"] - before["found"]) / now["valid"])
    return max(usable, key=score, default=None)


def call_brief(r, first_name):
    if r["held"]:
        return f"# {r['name']}: HELD\n\n{r['issues'][0]['summary']}\n"
    e, c, lines = r["enquiries"], r["calendar"], [f"# Call brief: {r['name']} ({first_name})", ""]
    lines += [f"**Next action:** {r['next_action']}", ""]
    money = r["billing"]
    if money.get("period_end"):
        value = f"£{money['amount'] / 100:.2f}" if money.get("amount") is not None else "amount unknown"
        lines.append(f"- Billing: {money.get('status')}, {value} on {day(money['period_end'])}. Not collected until Stripe shows it.")
    if e:
        t = e["totals"]
        lines.append(f"- Demand ({day(e['period_start'])} to {day(e['period_end'])}): {t['genuine']} confirmed job enquiries{' (not all reviewed)' if e['not_reviewed'] else ''}. {t['raw']} inbound events from {e['unique_contacts']} contacts: {t['other']} sales, spam or personal, {t['uncertain']} uncertain, {t['repeat']} repeats.")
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
        lines.append(f"- Reviews: {rv['total']}, {rv.get('unreplied', 'unknown')} unanswered. Review requests sent from the app: {rv.get('requests_sent', 'unknown')}.")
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


def draft_blockers(r, fortnightly=False):
    """Reasons a client draft must not go out as it stands."""
    stop = [i["summary"] for i in r["issues"] if i["type"] in ("unsupported_claims", "enquiry_route_broken")]
    return stop + r["calendar"]["fortnightly_blocked" if fortnightly else "blocked"]


def client_map(m, area):
    now, before = m["now"], m["before"]
    check = f"On {day(m['scanned'])} we checked Google Maps for '{m['term']}' from {now['valid']} places around {area or 'your area'}."
    reach = (f"Your business appeared in the results at {now['found']} of those places"
             if now["found"] else "Your business didn't appear in the results we checked")
    if before:
        reach += f", compared with {before['found']} on {day(m['baseline'])}"
    text = f"{check} {reach}."
    if now["top3"]:
        count = "one" if now["top3"] == 1 else now["top3"]
        text += f" At {count} of those places, you were among the first three businesses shown."
    return text


def monthly_draft(r, first_name):
    """Returns (text, blockers). A blocker means do not send without fixing it."""
    if r["held"]:
        return None, ["identity held"]
    blockers = draft_blockers(r)
    area = r["identity"].get("town", "your area")
    lines = [f"Hi {first_name}, here's your monthly update from VANTIVE."]
    e = r["enquiries"]
    if e and e["totals"]["genuine"]:
        lines.append(f"From {day(e['period_start'])} to {day(e['period_end'])} we confirmed {e['totals']['genuine']} job "
                     + ("enquiry." if e["totals"]["genuine"] == 1 else "enquiries."))
    if m := best_map(r["maps"]):
        lines.append(client_map(m, area))
    rv = r["reviews"]
    if rv.get("total") is not None:
        lines.append(f"You're on {rv['total']} Google reviews" + (" and we've replied to every one." if rv["total"] > 0 and rv.get("unreplied") == 0 else "."))
    if r["work_done"]:
        lines.append("Our work so far includes " + ", ".join(r["work_done"]) + ".")
    if target := review_target(rv):
        lines.append(f"Offer the review card or send a request after each job. {target - rv['total']} more takes you to {target}.")
    if len(lines) == 1:
        return None, blockers + ["no verified progress to report"]
    return "\n\n".join(lines), blockers


def fortnightly_draft(r, first_name):
    if r["held"]:
        return None, ["identity held"]
    rv = r["reviews"]
    lines = [f"Hi {first_name}, quick update from VANTIVE."]
    if (m := best_map(r["maps"])) and m["before"] and m["now"]["found"] > m["before"]["found"]:
        lines.append(client_map(m, r["identity"].get("town")))
    if rv.get("total") is not None:
        lines.append(f"You now have {rv['total']} Google reviews.")
    if target := review_target(rv):
        lines.append(f"{target - rv['total']} more gets you to {target}. Offer the review card or send a request after each job.")
    blockers = draft_blockers(r, fortnightly=True)
    if len(lines) == 1:
        return None, blockers + ["no verified progress to report"]
    return " ".join(lines), blockers
