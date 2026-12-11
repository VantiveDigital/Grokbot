#!/usr/bin/env python3
"""Sales bot check (read-only): VANTIVE pipeline, warm leads gone quiet, unread inbound calls/texts.
Runs vantive_pipeline.py if its data is over 6 hours old. Usage: venv/bin/python scripts/check_sales.py"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import uk_today  # noqa: E402


def main():
    d = Digest("Sales")
    p, age, err = fresh("vantive_pipeline", max_age_h=6, run_args=[])
    d.age("pipeline", age)
    if not p:
        d.need(f"pipeline unreadable: {err}")
        return d.print()
    warm, stale = p.get("warm", []), p.get("stale", [])
    recent = [s for s in stale if (s.get("days_in_stage") or 0) <= 30]
    d.note(f"{len(p.get('open', []))} open opportunities, {len(warm)} warm; won {len(p.get('won_30d', []))}, lost {len(p.get('lost_30d', []))} in 30 days")
    appt = [w for w in warm if "appointment" in (w.get("stage") or "").lower() and (w.get("days_in_stage") or 0) <= 30]
    for w in appt:
        d.need(f"Appointment set: {w['name']} ({w['days_in_stage']}d ago)")
    for u in [u for u in p.get("unread", []) if "error" not in u][:4]:
        d.need(f"Unread inbound {u['type'].replace('TYPE_', '').lower()} from {u['contact']} ({u['days_ago']}d ago)")
    if recent:
        d.need(f"{len(recent)} warm leads went quiet in the last 30 days: " + ", ".join(s['name'] for s in recent[:4]))
        d.do("Chase the freshest quiet leads first; check their WhatsApp and GHL history, then draft a tailored text for Doodle")
    if p.get("unread"):
        d.do("Call back / reply to unread inbound (draft only; Doodle decides)")
    if len(stale) - len(recent) > 0:
        d.note(f"{len(stale) - len(recent)} older warm leads quiet for 30+ days (reactivation list in vantive_pipeline JSON)")
    d.print()


if __name__ == "__main__":
    main()
