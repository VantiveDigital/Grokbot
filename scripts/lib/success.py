"""Client success rules. Pure functions over saved evidence: no network, no model, no sender.

One evidence file per client goes in, one private record comes out. The call brief,
exception list and drafts are all derived from that record (lib/drafts.py).
Schemas: docs/client-success.md.
"""
import hashlib
from datetime import date, datetime, timedelta

from client_stats import MAP_SLIP, drop_flag, window

from .common import UK

MISSED = {"no-answer", "busy", "failed", "voicemail", "canceled", "cancelled"}
INBOUND = ("call", "chat", "form", "sms")
PRIORITY = ("urgent", "due_soon", "investigate", "data_gap", "monitor")
SEND_WEEKDAYS = {1, 2, 3}  # Tue, Wed, Thu, as Groundwork's send-window.ts
MIN_GRID_COVERAGE = 0.9    # fewer valid points than this and a map comparison is suppressed
MAX_AGE_HOURS = {"groundwork": 36, "ghl": 36, "stripe": 36, "google": 168, "site": 168}


def when(value):
    """Timezone-aware ISO string -> UK datetime. Naive times are refused."""
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if not dt.tzinfo:
        raise ValueError("naive timestamp")
    return dt.astimezone(UK)


# ---------------------------------------------------------------- identity

def identity_conflicts(identity, evidence):
    """Every source block must carry the same verified ids. Names are never compared."""
    bad = []
    for key in ("client_id", "slug"):
        if not identity.get(key):
            bad.append(f"missing {key}")
    pairs = {"ghl": ("location_id", "ghl_location_id"), "google": ("gbp_location_id", "gbp_location_id"),
             "stripe": ("subscription_id", "stripe_subscription_id"), "groundwork": ("client_id", "client_id")}
    for source, (field, expected) in pairs.items():
        got = (evidence.get(source) or {}).get(field)
        if str(got or "").strip() and got != identity.get(expected):
            bad.append(f"{source} {field} does not match the registry")
    return bad


# ---------------------------------------------------------------- enquiries

def plural(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def classify(events, labels=None, window_days=7):
    """Count genuine demand once.

    labels: {event id or contact ref: {category, reason, confidence, new_job}} set by a
    reviewer. Anything unlabelled is 'uncertain', never genuine. Same input, same output.
    """
    labels = labels or {}
    groups, ledger, ids = {}, [], set()
    for e in sorted(events, key=lambda e: (when(e["at"]), e["id"])):
        if e.get("test") or e["id"] in ids or e.get("direction") != "inbound" or e.get("type") not in INBOUND:
            continue
        ids.add(e["id"])
        at, contact = when(e["at"]), e.get("contact") or e["id"]
        label = labels.get(e["id"]) or labels.get(contact) or {}
        category = label.get("category", "uncertain")
        if category not in {"other", "genuine", "outside_scope", "uncertain"}:
            category = "uncertain"
        row = {"id": e["id"], "at": e["at"], "type": e["type"], "contact": contact,
               "category": category, "original": None, "reason": label.get("reason", "not reviewed"),
               "sales": bool(label.get("sales")), "confidence": label.get("confidence", "none")}
        ledger.append(row)
        if category == "other":
            continue
        group = groups.get(contact)
        new_job = (labels.get(e["id"]) or {}).get("new_job") is True
        if not group or new_job or at - group["start"] > timedelta(days=window_days):
            returning = bool(group and not new_job)
            group = groups[contact] = dict(start=at, root=row, returning=returning, decisions=set())
        else:
            row.update(category="repeat", original=group["root"]["id"])
        if category not in ("genuine", "outside_scope"):
            continue
        root = group["root"]
        group["decisions"].add(category)
        if len(group["decisions"]) > 1 or (group["returning"] and category == "genuine"):
            root.update(category="uncertain", reason="conflicting labels or returning contact, check for a new job",
                        confidence="none")
        elif root["category"] == "uncertain":
            root.update(category=category, evidence_id=row["id"], confidence=row["confidence"], reason=row["reason"])
    return ledger_totals(ledger)


def ledger_totals(ledger):
    totals = {c: sum(1 for r in ledger if r["category"] == c)
              for c in ("genuine", "repeat", "other", "outside_scope", "uncertain")}
    totals["raw"] = len(ledger)
    return {"ledger": ledger, "totals": totals,
            "not_reviewed": sum(1 for r in ledger if r["reason"] == "not reviewed"),
            "sales_events": sum(1 for r in ledger if r["sales"]),
            "unique_contacts": len({r["contact"] for r in ledger})}


# ---------------------------------------------------------------- phone route

def call_handling(events, now):
    """Missed-call text-back behaviour, per contact, from message metadata only.

    Event kinds set by the collector: textback (workflow), native_textback, reminder.
    """
    by_contact = {}
    for e in events:
        if not e.get("test"):
            by_contact.setdefault(e.get("contact"), []).append(dict(e, when=when(e["at"])))
    out = {"missed": 0, "unrecovered": [], "duplicate_texts": [], "reminder_after_talk": [],
           "silent": [], "undelivered": [], "after_opt_out": [], "reminder_out_of_hours": []}
    for rows in by_contact.values():
        rows.sort(key=lambda r: (r["when"], r["id"]))
        texts = [r for r in rows if r.get("direction") == "outbound" and r["type"] == "sms"]
        opted_out = min((r["when"] for r in rows if r["type"] == "dnd"), default=None)
        out["undelivered"] += [t["id"] for t in texts if t.get("status") in ("undelivered", "failed")]
        if opted_out:
            out["after_opt_out"] += [t["id"] for t in texts if t["when"] > opted_out]
        out["reminder_out_of_hours"] += [t["id"] for t in texts
                                         if t.get("kind") == "reminder" and not in_window(t["when"])]
        for m in rows:
            if not (m["type"] == "call" and m.get("direction") == "inbound" and m.get("status") in MISSED):
                continue
            out["missed"] += 1
            near = [t for t in texts if 0 <= (t["when"] - m["when"]).total_seconds() <= 900]
            kinds = {t.get("kind") for t in near}
            if {"native_textback", "textback"} <= kinds:
                out["duplicate_texts"].append(m["id"])
            talked = [c for c in rows if c["type"] == "call" and c.get("status") == "completed"
                      and (c.get("duration") or 0) >= 20 and c["when"] > m["when"]]
            for t in texts:
                if t.get("kind") == "reminder" and t["when"] - m["when"] <= timedelta(hours=24):
                    if any(c["when"] < t["when"] for c in talked):
                        out["reminder_after_talk"].append(t["id"])
            # RC1: one text per rolling 24 hours from the last text; repeat calls do not reset it
            cooled = any(t.get("kind") in ("textback", "native_textback")
                         and timedelta(0) < m["when"] - t["when"] < timedelta(hours=24) for t in texts)
            texted_recently = any(timedelta(0) < m["when"] - t["when"] < timedelta(hours=24) for t in texts)
            if not near and not cooled and not texted_recently and not opted_out:
                if now - m["when"] > timedelta(minutes=15):
                    out["silent"].append({"id": m["id"], "at": m["at"]})
            back = near or [c for c in rows if c["type"] == "call" and c["when"] > m["when"]
                            and c.get("status") == "completed"
                            and c["when"] - m["when"] <= timedelta(hours=2)]
            if not back and now - m["when"] > timedelta(hours=2):
                out["unrecovered"].append(m["id"])
    for key in ("unrecovered", "duplicate_texts", "reminder_after_talk", "undelivered", "after_opt_out",
                "reminder_out_of_hours"):
        out[key] = sorted(set(out[key]))
    out["silent"].sort(key=lambda r: r["at"])
    return out


def in_window(moment):
    """Reminder hours: 09:00 to 19:00, Monday to Saturday, UK."""
    local = moment.astimezone(UK)
    return local.weekday() != 6 and 9 <= local.hour < 19


def expected_texts(events):
    """Offline simulation of the intended RC1 missed-call flow for one contact. Sends nothing.

    events: [{"at", "type": "miss" | "reply" | "call_completed" | "dnd" | "sms_error"}].
    Returns [(when, "textback" | "reminder")].
    """
    rows = sorted(((when(e["at"]), e["type"]) for e in events), key=lambda r: r[0])
    sent, last, opted_out = [], None, None
    for at, kind in rows:
        if kind == "dnd":
            opted_out = opted_out or at
        if kind != "miss" or (opted_out and at >= opted_out) or (last and at - last < timedelta(hours=24)):
            continue
        last = at
        sent.append((at, "textback"))
        due = at + timedelta(hours=4)
        while not in_window(due):
            due = (due + timedelta(days=due.hour >= 19 or due.weekday() == 6)).replace(hour=9, minute=0, second=0)
        cancelled = any(at < t <= due and k in ("reply", "call_completed", "dnd", "sms_error") for t, k in rows)
        if due <= at + timedelta(hours=24) and not cancelled:
            sent.append((due, "reminder"))
    return sent


# ---------------------------------------------------------------- map

def coverage(scan, term):
    """Top-3 coverage over valid points. A verified absence counts as outside the top 3."""
    cells = valid_cells(scan, term)
    if not cells:
        return None
    pos = list(cells.values())
    return {"top3": sum(1 for p in pos if p is not None and p <= 3),
            "found": sum(1 for p in pos if p is not None), "valid": len(pos), "points": scan["size"] ** 2}


def valid_cells(scan, term):
    size = scan.get("size")
    if type(size) is not int or size <= 0:
        return {}
    points = scan["terms"].get(term, [])
    # Legacy snapshots only supplied a dense, ordered array. Never infer missing slots.
    dense = all("row" not in p and "col" not in p for p in points)
    if dense and len(points) != size ** 2:
        return {}
    seen, cells = set(), {}
    for idx, p in enumerate(points):
        cell = divmod(idx, size) if dense else (p.get("row"), p.get("col"))
        if any(type(i) is not int or not 0 <= i < size for i in cell) or cell in seen:
            return {}
        seen.add(cell)
        rank = p.get("position")
        if p.get("error") or "position" not in p or (rank is not None and (type(rank) is not int or rank < 1)):
            continue
        if rank is None and not (p.get("no_results") or p.get("competitors")):
            if scan.get("failed_points") or (not dense and scan.get("failed_points") is None):
                continue
        cells[cell] = rank
    return cells if len(cells) >= MIN_GRID_COVERAGE * size ** 2 else {}


def compare_maps(scans):
    """Latest scan against the earliest comparable one. A changed grid is a new baseline."""
    if not scans:
        return []
    scans = sorted(scans, key=lambda s: s["at"])
    latest, out = scans[-1], []
    grid = lambda s: (s.get("grid_generation"), s.get("size"), s.get("radius_km"),
                      s.get("centre"), s.get("provider"))
    for term in latest["terms"]:
        now = coverage(latest, term)
        base = next((s for s in reversed(scans[:-1]) if grid(s) == grid(latest) and term in s["terms"]
                     and now and valid_cells(s, term).keys() == valid_cells(latest, term).keys()
                     and when(latest["at"]) - when(s["at"]) >= timedelta(days=7)), None)
        before = coverage(base, term) if base else None
        row = {"term": term, "scanned": latest["at"][:10], "now": now, "before": before,
               "baseline": base["at"][:10] if base else None,
               "status": "incomplete" if not now else "compared" if before else "new_baseline"}
        if row["status"] == "compared":
            row["change_points"] = round(100 * (now["top3"] / now["valid"] - before["top3"] / before["valid"]), 1)
        out.append(row)
    return out


# ---------------------------------------------------------------- calendar

def send_date(renewal):
    """The sender of record: last Tue to Thu, 3 to 7 days before renewal (Groundwork)."""
    day = renewal
    for back in range(3, 8):
        day = renewal - timedelta(days=back)
        if day.weekday() in SEND_WEEKDAYS:
            return day
    return renewal - timedelta(days=3)


def calendar_view(identity, billing, reporting, today):
    from report_due import schedule
    out = {"gaps": [], "blocked": []}
    live = reporting.get("live_since")
    live = date.fromisoformat(live) if live else None
    if not live:
        out["gaps"].append("profile live date not recorded")
    elif not reporting.get("reports_since"):
        out["gaps"].append("reports_since is empty, so Groundwork's first-report hold cannot apply")
    blocked = out["blocked"]
    if reporting.get("reports_enabled") is not True:
        blocked.append("reports switched off")
    if reporting.get("opted_out") is not False:
        blocked.append("client opted out" if reporting.get("opted_out") else "opt-out status unknown")
    if reporting.get("recipient_verified") is not True:
        blocked.append("report recipient not verified")
    if billing.get("status") not in ("active", "trialing", "past_due", "unpaid"):
        blocked.append("billing " + (billing.get("status") or "unverified"))
    if identity.get("status") and identity["status"] not in ("active", "setting_up"):
        blocked.append("client not active or setting up")
    if not live:
        blocked.append("profile live date not recorded")
    out["fortnightly_blocked"] = blocked.copy()
    if live and (today - live).days < 14:
        out["fortnightly_blocked"].append("under 14 days live")
    end = billing.get("period_end")
    if not end:
        for key in ("gaps", "blocked", "fortnightly_blocked"):
            out[key].append("no verified renewal date")
        return out
    renews = when(end).date()
    send = send_date(renews)
    out.update(renews=renews.isoformat(), groundwork_send=send.isoformat(), groundwork_send_time="18:00")
    _, events = schedule(renews, live, today - timedelta(days=1), 45)
    planned = [e for e in events if e["kind"] == "monthly_report" and e["payment"] == renews.isoformat()]
    if planned:
        out["planning_date"] = planned[0]["date"]
    if live:
        out["days_live_on_send"] = (send - live).days
        if (send - live).days < 28:
            out["blocked"].append("under 28 days live on the send date")
    return out


def cycle_sends(reporting, renewal):
    """Sends that belong to this billing cycle, so last month's report never hides this one."""
    start = date.fromisoformat(renewal) - timedelta(days=14)
    return [s for s in reporting.get("sends") or [] if when(s["at"]).date() >= start]


def delivery_state(reporting):
    """Each stage needs its own evidence. A missing view says nothing about being ignored."""
    sends = reporting.get("sends") or []
    return {"scheduled": reporting.get("scheduled"), "prepared": reporting.get("prepared"),
            "sent": max((s["at"] for s in sends), default=None),
            "delivered": max((s["at"] for s in sends if s.get("status") == "delivered"), default=None),
            "viewed": reporting.get("viewed")}


# ---------------------------------------------------------------- record

def observation(ref, source, record, metric, unit, start, end, collected, value, completeness="complete", error=None):
    return {"client_ref": ref, "source": source, "source_record_ref": record, "metric": metric,
            "unit": unit, "period_start": start, "period_end": end, "collected_at": collected,
            "value": value if completeness == "complete" else None,
            "completeness": completeness, "error": error}


def freshness(evidence, now):
    out = {}
    for source, limit in MAX_AGE_HOURS.items():
        block = evidence.get(source)
        if not block or block.get("error"):
            out[source] = {"status": "missing", "error": (block or {}).get("error", "not collected")}
            continue
        try:
            age = (now - when(block.get("collected_at"))).total_seconds() / 3600
        except (ValueError, TypeError):
            out[source] = {"status": "missing", "error": "invalid collection time"}
            continue
        capped = bool(block.get("limits_hit"))
        status = "stale" if age > limit or age < -1 else "capped" if capped else "ok"
        out[source] = {"status": status, "age_hours": round(age, 1)}
    return out


def build(evidence, labels=None, promises=None, now=None):
    now = now or datetime.now(UK)
    today = now.date()
    identity = evidence.get("identity") or {}
    ref = identity.get("client_id") or "unknown"
    conflicts = identity_conflicts(identity, evidence)
    base = {"schema": 1, "client_ref": ref, "slug": identity.get("slug"), "name": identity.get("name"),
            "built_at": now.isoformat(timespec="seconds")}
    if conflicts:
        hold = _issue(ref, "identity_conflict", "urgent", "; ".join(conflicts),
                      "Fix the registry mapping before using anything for this client.", conflicts)
        return dict(base, held=True, identity=identity, issues=[hold], next_action=hold["action"])

    fresh = freshness(evidence, now)
    # Missing IDs quarantine the source. Positive contradictions hold the client above.
    for source, field in (("ghl", "location_id"), ("google", "gbp_location_id"),
                          ("stripe", "subscription_id"), ("groundwork", "client_id")):
        if fresh[source]["status"] == "ok" and not str(evidence[source].get(field) or "").strip():
            fresh[source] = {"status": "unbound", "error": "missing " + field}
    usable_evidence = {k: evidence[k] for k in fresh if fresh[k]["status"] == "ok"}
    ghl, google, stripe, gw, site = (usable_evidence.get(k) or {} for k in ("ghl", "google", "stripe", "groundwork", "site"))
    ghl_ok = fresh["ghl"]["status"] == "ok"
    events = ghl.get("events") or []
    enquiries = None
    if ghl_ok:
        end = min(today, when(ghl["collected_at"]).date(), date.fromisoformat(ghl.get("to") or today.isoformat()))
        start = max(end - timedelta(days=29), date.fromisoformat(ghl.get("from") or end.isoformat()))
        # Match against the full lookback. Only count jobs first seen in the reporting window.
        ledger = classify([e for e in events if when(e["at"]) <= min(now, when(ghl["collected_at"]))], labels)["ledger"]
        enquiries = ledger_totals([row for row in ledger if start <= when(row["at"]).date() <= end])
        enquiries.update(period_start=start.isoformat(), period_end=end.isoformat())
    handling = call_handling(events, now) if ghl_ok else None
    maps = compare_maps(gw.get("scans") or []) if fresh["groundwork"]["status"] == "ok" else []
    reporting = gw.get("reporting") or {}
    billing = stripe if fresh["stripe"]["status"] == "ok" else {}
    calendar = calendar_view(identity, billing, reporting, today)
    promises = [p for p in (promises or []) if p.get("status") != "done"]

    observations = []
    collected = lambda b: b.get("collected_at")
    for source, block, metric, unit, key in [
        ("google", google, "google_call_taps", "taps", "calls"),
        ("google", google, "website_clicks", "clicks", "websiteClicks"),
        ("google", google, "profile_views", "views", "views"),
    ]:
        usable = fresh[source]["status"] == "ok"
        observations.append(observation(ref, source, block.get("gbp_location_id"), metric, unit,
                                        block.get("from"), block.get("to"), collected(block),
                                        block.get(key), "complete" if usable and block.get(key) is not None else "unknown",
                                        None if usable else fresh[source].get("error", fresh[source]["status"])))
    calls = [e for e in events if e["type"] == "call" and e.get("direction") == "inbound" and not e.get("test")]
    observations.append(observation(ref, "ghl", ghl.get("location_id"), "inbound_calls", "calls",
                                    ghl.get("from"), ghl.get("to"), collected(ghl), len(calls),
                                    "complete" if ghl_ok else "unknown",
                                    None if ghl_ok else fresh["ghl"].get("error", fresh["ghl"]["status"])))
    reviews = dict(google.get("reviews") or {})
    if not gw or (gw.get("scans") and not all(m["now"] for m in maps)):
        reviews.pop("third_place_typical", None)
    if not ghl_ok:
        reviews.pop("requests_sent", None)
    observations.append(observation(ref, "google", google.get("gbp_location_id"), "reviews_total", "reviews",
                                    None, google.get("to"), collected(google), reviews.get("total"),
                                    "complete" if reviews.get("total") is not None and fresh["google"]["status"] == "ok" else "unknown"))

    issues = find_issues(ref, usable_evidence, fresh, maps, handling, enquiries, calendar, reporting, promises, billing, now)
    return dict(base, held=False, identity=identity, freshness=fresh, observations=observations,
                billing=billing, enquiries=enquiries, call_handling=handling, maps=maps,
                reviews=reviews, calendar=calendar, delivery=delivery_state(reporting),
                work_done=gw.get("work_done") or [], promises=promises,
                site=site, trends=gw.get("trends") or {},
                issues=issues, next_action=issues[0]["action"] if issues else "Nothing needs doing.")


def _issue(ref, kind, priority, summary, action, facts):
    """ref + kind is stable across runs. The fingerprint holds facts, never run times."""
    fingerprint = hashlib.sha256(repr((kind, priority, facts)).encode()).hexdigest()[:16]
    return {"ref": f"{ref}:{kind}", "type": kind, "priority": priority, "summary": summary,
            "action": action, "fingerprint": fingerprint}


def find_issues(ref, evidence, fresh, maps, handling, enquiries, calendar, reporting, promises, billing, now):
    today, out = now.date(), []
    add = lambda *a: out.append(_issue(ref, *a))
    site, google = evidence.get("site") or {}, evidence.get("google") or {}
    if site.get("unsupported_claims"):
        claims = sorted(site["unsupported_claims"])
        add("unsupported_claims", "urgent", "Live pages make claims with no evidence: " + "; ".join(claims),
            "Confirm with the client, otherwise remove the claims from the site and profile.", claims)
    if site.get("claims_to_check"):
        claims = sorted(site["claims_to_check"])
        add("claims_to_check", "investigate", "Site quotes a third-party profile the form never gave: " + "; ".join(claims),
            "Open the profile and check it is theirs and the numbers match.", claims)
    if site.get("broken"):
        add("enquiry_route_broken", "urgent", f"Enquiry route broken: {site['broken']}",
            "Fix, then retest with an approved test contact.", site["broken"])
    send = calendar.get("groundwork_send")
    if send and not calendar["blocked"] and not cycle_sends(reporting, calendar["renews"]):
        days = (date.fromisoformat(send) - today).days
        if days < 0 <= (date.fromisoformat(calendar["renews"]) - today).days:
            add("delivery_unconfirmed", "due_soon",
                f"Report was due {send} and there is no send record.",
                "Check the message log before sending anything, so it never goes twice.", [send])
        elif 0 <= days <= 7:
            add("report_due", "due_soon", f"Report goes out {send}. Nothing sent yet.",
                "Check the figures and the draft.", [send])
    if billing.get("status") == "trialing" and billing.get("period_end"):
        days = (when(billing["period_end"]).date() - today).days
        if 0 <= days <= 7:
            end = when(billing["period_end"]).date().isoformat()
            add("trial_ending", "due_soon", f"Trial ends {end}. First charge follows.",
                "Call with the evidence before the charge date.", [end])
    if billing.get("status") in ("past_due", "unpaid"):
        add("billing_problem", "due_soon", f"Subscription is {billing['status']}.",
            "Private. Nik decides what happens; do not chase from this list.", [billing["status"]])
    for p in promises:
        if p.get("due") and date.fromisoformat(p["due"]) <= today + timedelta(days=2):
            add(f"promise_{p['id']}", "due_soon", f"Promise due {p['due']}: {p['what']}. Delivery unconfirmed.",
                "Check the channel it was promised on. Do not send again until checked.", [p["id"], p["due"]])
    if handling:
        if handling["duplicate_texts"]:
            add("textback_duplicate", "investigate",
                f"{plural(len(handling['duplicate_texts']), 'missed call')} got both the native and the workflow text-back.",
                "Turn off the native missed-call text back in this sub-account.", ["native+workflow"])
        if handling["silent"]:
            last = handling["silent"][-1]["at"][:10]
            add("textback_silent", "investigate",
                f"{plural(len(handling['silent']), 'missed call')} outside the cooldown got no text, latest {last}.",
                "Check the workflow's re-entry and trigger settings, then test with an approved number.",
                [len(handling["silent"]), last])
        if handling["reminder_after_talk"]:
            add("reminder_not_cancelled", "investigate",
                f"{plural(len(handling['reminder_after_talk']), 'reminder')} sent after a conversation had happened.",
                "Check the cancel-reminder step.", ["reminder"])
        if handling["reminder_out_of_hours"]:
            add("reminder_out_of_hours", "investigate",
                f"{plural(len(handling['reminder_out_of_hours']), 'reminder')} sent outside 09:00 to 19:00 Monday to Saturday.",
                "Check the reminder step's time window.", ["window"])
        if handling["after_opt_out"]:
            add("text_after_opt_out", "urgent", "Texts went to a contact after opt-out.",
                "Stop the workflow for that contact and check DND handling.", handling["after_opt_out"])
    unread = enquiries and enquiries["not_reviewed"] and not enquiries["totals"]["genuine"]
    if unread and enquiries["totals"]["raw"] >= 5:
        add("enquiries_unreviewed", "monitor",
            f"{plural(enquiries['not_reviewed'], 'inbound event')} not reviewed, so job enquiries are unknown.",
            "Label them before quoting any enquiry figure.", ["unreviewed"])
    if enquiries and not unread and enquiries["totals"]["raw"] >= 5 and not enquiries["totals"]["genuine"]:
        t = enquiries["totals"]
        add("no_genuine_enquiry", "investigate",
            f"No confirmed job enquiry in {t['raw']} inbound events ({t['other']} other, {t['uncertain']} uncertain).",
            "Ask the client which calls were customers. Do not report the call count as demand.", ["none"])
    for m in maps:
        if m["status"] == "compared" and m["change_points"] <= -MAP_SLIP:
            add(f"map_down_{m['term']}", "investigate", f"'{m['term']}' top-3 coverage down {-m['change_points']} points.",
                "Check profile changes and competitors before acting.", [m["term"], m["scanned"]])
    for name, values in (evidence.get("groundwork") or {}).get("trends", {}).items():
        w = window(values["now"], values["before"])
        if drop_flag(name, name.replace("_", " "), w):
            add(f"{name}_down", "investigate", f"{name.replace('_', ' ')} down from {w['before']} to {w['now']}.",
                "Check tracking first, then cause.", [w["before"], w["now"]])
    unreplied = (google.get("reviews") or {}).get("unreplied")
    if unreplied:
        add("unreplied_reviews", "investigate", f"{plural(unreplied, 'review')} without a reply.", "Reply.", [unreplied])
    gaps = [f"{s} {v['status']}" for s, v in fresh.items() if v["status"] != "ok"] + calendar["gaps"]
    if gaps:
        add("data_gap", "data_gap", "; ".join(gaps), "Re-collect the named source or fill the field.", sorted(gaps))
    return sorted(out, key=lambda i: (PRIORITY.index(i["priority"]), i["type"]))


def wake_items(records):
    """Input for `wake.py care`: changed issues only, no run timestamps."""
    return {"items": [{"ref": i["ref"], "priority": i["priority"], "fingerprint": i["fingerprint"]}
                      for r in records for i in r["issues"] if i["priority"] != "monitor"]}
