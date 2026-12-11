#!/usr/bin/env python3
"""Which standard VANTIVE workflows are published in each client's GHL sub-account (read-only GET /workflows/).
Standard set (by name, case-insensitive): Missed Call Text Back, Conversation AI, Inbound Call, a contact
form workflow (AI Studio Contact Form or Contact Form), Review Request, Job Completed, No Review Close.
Usage:
  venv/bin/python scripts/ghl_workflows.py [--client slug]
Writes data/ghl_workflows/<slug>/<date>.json.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.common import save_json  # noqa: E402
from lib.ghl import Ghl, GhlError  # noqa: E402

STANDARD = {"missed call text back": r"missed call text", "conversation ai": r"conversation ai", "inbound call": r"inbound call",
            "contact form": r"contact fo", "review request": r"review request", "job completed": r"job completed", "no review close": r"no review close"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    a = ap.parse_args()
    cs = [clients.get(a.client)] if a.client else clients.active()
    print("GHL workflows (standard set published?)")
    for c in cs:
        loc = c.get("ghl_location_id")
        if not loc:
            print(f"  {c['name']}: no GHL sub-account on file")
            continue
        try:
            wfs = Ghl(loc).get("/workflows/", {"locationId": loc}).get("workflows", [])
        except GhlError as e:
            print(f"  {c['name']}: {e}")
            continue
        state = {}
        for key, rx in STANDARD.items():
            hits = [w for w in wfs if re.search(rx, w.get("name", ""), re.I)]
            state[key] = "published" if any(w.get("status") == "published" for w in hits) else ("draft" if hits else "missing")
        save_json("ghl_workflows", c["slug"], {"client": c["slug"], "standard": state,
                                               "workflows": [{"name": w.get("name"), "status": w.get("status"), "updatedAt": w.get("updatedAt")} for w in wfs]})
        bad = [f"{k} {v}" for k, v in state.items() if v != "published"]
        print(f"  {c['name']}: {len(wfs)} workflows; MCTB {state['missed call text back']}" + (f" | not live: {', '.join(bad)}" if bad else " | all standard live"))


if __name__ == "__main__":
    main()
