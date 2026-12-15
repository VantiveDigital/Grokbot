"""Private call prep for Nik. Read saved results only, never contact a client."""
import argparse
import json
import sys
from datetime import date

from lib.checks import latest
from lib.common import uk_today


def brief(slug, stats, due, today):
    facts, gaps, actions = [], [], []
    row, age = stats
    if not row or row.get("client") != slug or age is None or not 0 <= age <= 168:
        gaps.append("Refresh this client's weekly stats")
        row = {}
    for source in row.get("source_errors", {}):
        gaps.append(f"Check {source} access")
    for source, metric, label, end in [
        ("ghl", "calls", "GHL inbound calls", "to"),
        ("ghl", "leads", "GHL enquiries and forms (unqualified)", "to"),
        ("google", "calls", "Google call taps", "covered_to"),
    ]:
        data = row.get(source) or {}
        values = data.get("d30", {}).get(metric) or {}
        if source in row.get("source_errors", {}) or data.get("limits_hit"):
            if data.get("limits_hit") and "GHL results capped" not in gaps:
                gaps.append("GHL results capped")
            continue
        try:
            days = (today - date.fromisoformat(data[end])).days
        except (KeyError, ValueError, TypeError):
            days = -1
        if not 0 <= days <= 10 or any(type(values.get(k)) is not int for k in ("now", "before")):
            gaps.append(f"{label} missing or stale")
            continue
        facts.append(f"{label} to {data[end]}: {values['now']} vs {values['before']}")
    reviews = row.get("reviews") or {}
    if "reviews" not in row.get("source_errors", {}):
        if reviews.get("unreplied"):
            actions.append(f"Check {reviews['unreplied']} unanswered reviews")
        if reviews.get("new_week"):
            facts.append(f"New reviews in the last reported week: {reviews['new_week']}")
    for flag in row.get("flags", []):
        if flag["kind"] in ("source-broken", "unreplied"):
            continue
        if flag["kind"] in ("calls-down", "leads-down", "missed-not-texted") and not any(x.startswith("GHL inbound") for x in facts):
            continue
        if flag["kind"].startswith("google-") and not any(x.startswith("Google call") for x in facts):
            continue
        actions.append(flag["detail"])
    schedule, hours = due
    client = next((c for c in (schedule or {}).get("clients", []) if c.get("client") == slug), None)
    if not client or client.get("skipped") or hours is None or not 0 <= hours <= 12 or schedule.get("today") != today.isoformat():
        gaps.append("Confirm report dates")
    else:
        for event in client.get("due", []):
            kind = event["kind"].replace("_", " ")
            status = event.get("blocked") or "verify delivery separately"
            actions.append(f"{kind} scheduled {event['date']} ({status})")
    return {"client": slug, "period": "30 days vs previous 30 unless stated",
            "facts": facts, "check_before_call": actions, "data_gaps": gaps,
            "ask": "Which enquiries turned into work, and what would you like more of?"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--client", required=True)
    args = p.parse_args()
    from lib.clients import get
    slug = get(args.client)["slug"]
    result = brief(slug, latest("client_stats", slug), latest("report_due"), uk_today())
    print(json.dumps(result, indent=2))
    return 1 if result["data_gaps"] else 3 if result["check_before_call"] else 0


if __name__ == "__main__":
    sys.exit(main())
