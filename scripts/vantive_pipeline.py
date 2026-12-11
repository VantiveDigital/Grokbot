#!/usr/bin/env python3
"""VANTIVE's own sales pipeline in GHL (read-only, GHL_VANTIVE_PIT): open opportunities by stage,
stale leads (no stage change or update for --stale days), won/lost in the last 30 days, and
unread inbound conversations waiting on a reply.
Usage:
  venv/bin/python scripts/vantive_pipeline.py [--stale 7] [--pipeline "name"]
Writes data/vantive_pipeline/_all/<date>.json.
"""
import argparse
import re
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.common import die, parse_dt, redact, save_json  # noqa: E402
from lib.ghl import VANTIVE_LOCATION, Ghl, GhlError  # noqa: E402

import json as _j, os as _o, pathlib as _p
_OWNER = _o.environ.get("VANTIVE_OWNER_PHONE") or (_j.loads((_p.Path(__file__).resolve().parent.parent/"owner.json").read_text()).get("owner_phone","") if (_p.Path(__file__).resolve().parent.parent/"owner.json").exists() else "")
TEST_PHONES = {_OWNER} if _OWNER else set()
# Bulk / parked stages are not "stale leads"; warm = everything else (New Lead, Interested, Appointment set...)
COLD = re.compile(r"^(sms outreach|cold call|long term nurture|not interested|lost|dead)$", re.I)


def days_ago(v):
    d = parse_dt(v)
    return None if not d else (datetime.now(timezone.utc) - d).days


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stale", type=int, default=7)
    ap.add_argument("--pipeline")
    a = ap.parse_args()
    try:
        api = Ghl(VANTIVE_LOCATION)
        pipes = api.get("/opportunities/pipelines", {"locationId": VANTIVE_LOCATION}).get("pipelines", [])
    except GhlError as e:
        die(f"VANTIVE GHL: {e}", 0)
    stage_name = {s["id"]: s["name"] for p in pipes for s in p.get("stages", [])}
    pipe_name = {p["id"]: p["name"] for p in pipes}
    opps, page = [], 1
    while page and page < 30:
        j = api.get("/opportunities/search", {"location_id": VANTIVE_LOCATION, "limit": 100, "page": page})
        opps += j.get("opportunities", [])
        page = page + 1 if len(j.get("opportunities", [])) == 100 else None
    if a.pipeline:
        opps = [o for o in opps if pipe_name.get(o.get("pipelineId"), "").lower() == a.pipeline.lower()]
    rows = []
    for o in opps:
        ct = o.get("contact") or {}
        if (ct.get("phone") or "") in TEST_PHONES:
            continue
        rows.append({"id": o["id"], "name": o.get("name") or ct.get("name"), "pipeline": pipe_name.get(o.get("pipelineId")), "stage": stage_name.get(o.get("pipelineStageId"), o.get("pipelineStageId")),
                     "status": o.get("status"), "value": o.get("monetaryValue"), "days_in_stage": days_ago(o.get("lastStageChangeAt") or o.get("createdAt")),
                     "days_since_update": days_ago(o.get("updatedAt")), "days_since_status_change": days_ago(o.get("lastStatusChangeAt")), "contact_id": o.get("contactId")})
    open_ = [r for r in rows if r["status"] == "open"]
    warm = [r for r in open_ if not COLD.match(r["stage"] or "")]
    stale = sorted([r for r in warm if (r["days_since_update"] or 0) >= a.stale and (r["days_in_stage"] or 0) >= a.stale], key=lambda r: (r["days_in_stage"] or 0))  # freshest first: most worth chasing
    won30 = [r for r in rows if r["status"] == "won" and (r["days_since_status_change"] or 999) <= 30]
    lost30 = [r for r in rows if r["status"] in ("lost", "abandoned") and (r["days_since_status_change"] or 999) <= 30]
    by_stage = {}
    for r in open_:
        k = f"{r['pipeline']} / {r['stage']}"
        by_stage[k] = by_stage.get(k, 0) + 1
    unread = []
    try:
        cj = api.get("/conversations/search", {"locationId": VANTIVE_LOCATION, "limit": 50, "sort": "desc", "sortBy": "last_message_date"})
        for c in cj.get("conversations", []):
            if c.get("unreadCount") and c.get("lastMessageDirection") == "inbound" and (c.get("phone") or "") not in TEST_PHONES:
                unread.append({"contact": c.get("contactName") or c.get("fullName") or c.get("phone"), "type": c.get("lastMessageType"),
                               "days_ago": days_ago(c.get("lastMessageDate")), "preview": (c.get("lastMessageBody") or "")[:80]})
    except GhlError as e:
        unread = [{"error": redact(e)[:100]}]
    path = save_json("vantive_pipeline", "_all", {"stale_days": a.stale, "by_stage": by_stage, "open": open_, "warm": warm, "stale": stale, "won_30d": won30, "lost_30d": lost30, "unread": unread})
    print(f"VANTIVE pipeline: {len(open_)} open ({len(warm)} warm), {len(won30)} won and {len(lost30)} lost in 30 days; {len(stale)} warm leads stale ({a.stale}+ days)")
    for k, v in sorted(by_stage.items(), key=lambda x: -x[1])[:6]:
        print(f"  {k}: {v}")
    print(f"  of the stale: {len([r for r in stale if (r['days_in_stage'] or 0) <= 30])} went quiet in the last 30 days, {len([r for r in stale if (r['days_in_stage'] or 0) > 30])} older")
    for r in stale[:5]:
        print(f"  STALE: {r['name']} ({r['stage']}, {r['days_in_stage']}d in stage)")
    print(f"  unread inbound conversations: {len([u for u in unread if 'error' not in u])}" + "".join(f"\n    {u['contact']} ({u['type']}, {u['days_ago']}d)" for u in unread[:4] if "error" not in u))
    print(f"  saved {path}")


if __name__ == "__main__":
    main()
