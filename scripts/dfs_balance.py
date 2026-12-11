#!/usr/bin/env python3
"""DataForSEO balance alarm (free call: GET /appendix/user_data).
Shows the balance, spend since the last check (from the previous saved file) and raises ALARM
when the balance is under --min (default $5) or spend since last check is over --max-spend (default $2).
Usage:
  venv/bin/python scripts/dfs_balance.py [--min 5] [--max-spend 2]
Writes data/dfs_balance/_all/<date>.json.
"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import dfs  # noqa: E402
from lib.common import DATA, die, save_json  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=float, default=5.0)
    ap.add_argument("--max-spend", type=float, default=2.0)
    a = ap.parse_args()
    try:
        bal = dfs.balance()
    except Exception as e:
        die(f"DataForSEO balance check failed: {e}")
    prev = sorted(glob.glob(os.path.join(DATA, "dfs_balance", "_all", "*.json")), key=os.path.getmtime)
    last = json.load(open(prev[-1])) if prev else None
    spent = round(last["balance"] - bal, 4) if last and last["balance"] >= bal else None
    alarms = []
    if bal < a.min:
        alarms.append(f"balance ${bal:.2f} is under ${a.min:.2f}")
    if spent is not None and spent > a.max_spend:
        alarms.append(f"${spent:.2f} spent since {last['_meta']['generated_at'][:16]}")
    path = save_json("dfs_balance", "_all", {"balance": round(bal, 4), "previous": last and last["balance"], "spent_since_previous": spent, "alarms": alarms})
    print(f"DataForSEO balance ${bal:.2f}" + (f"; ${spent:.3f} spent since last check ({last['_meta']['generated_at'][:16]})" if spent is not None else "; first check" if not last else "; topped up since last check"))
    for x in alarms:
        print(f"  ALARM: {x}")
    print(f"  saved {path}")


if __name__ == "__main__":
    main()
