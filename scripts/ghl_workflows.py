#!/usr/bin/env python3
"""Which standard VANTIVE workflows are published in each client's GHL sub-account (read-only GET /workflows/).
Read RC1.md for installation tests. Legacy accounts have a separate basic inventory.
Usage:
  venv/bin/python scripts/ghl_workflows.py [--client slug]
Writes data/ghl_workflows/<slug>/<date>.json.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.common import save_json  # noqa: E402
from lib.ghl import Ghl, GhlError  # noqa: E402

from lib.workflow_profile import inventory


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--profile", choices=["auto", "basic", "rc1"])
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
        result = inventory(wfs, a.profile or c.get("snapshot_profile", "auto"))
        state = result["standard"]
        save_json("ghl_workflows", c["slug"], {"client": c["slug"], **result,
                                               "workflows": [{"name": w.get("name"), "status": w.get("status"), "updatedAt": w.get("updatedAt")} for w in wfs]})
        bad = [f"{k} {v}" for k, v in state.items() if v != "published"]
        bad.extend("unexpected live " + n for n in result["conflicts"])
        print(f"  {c['name']} ({result['profile']}): " + (", ".join(bad) if bad else "inventory matched, delivery untested"))


if __name__ == "__main__":
    main()
