#!/usr/bin/env python3
"""Director (Doodle) check: one compact digest across every bot. Runs each check_<bot>.py whose
digest is over --max-age hours old (default 12), then prints the top items per bot.
Read-only; nothing is sent, edited, charged or deleted.
Usage: venv/bin/python scripts/check_director.py [--max-age 12] [--per-bot 3]"""
import argparse
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import uk_today  # noqa: E402

BOTS = [("Sales", "check_sales"), ("Onboarding", "check_onboarding"), ("Client Care", "check_client_care"), ("Google & Web", "check_google_web"),
        ("Ads", "check_ads"), ("Money & Inbox", "check_money_inbox"), ("Ops & QA", "check_ops_qa"), ("Research", "check_research"), ("SEO", "check_seo")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-age", type=float, default=12)
    ap.add_argument("--per-bot", type=int, default=3)
    a = ap.parse_args()
    d = Digest("Director")
    for bot, script in BOTS:
        data, age = latest(script)
        if data is None or age > a.max_age:
            ok, out = run(f"{script}.py", timeout=1200)
            data, age = latest(script)
            if not ok or data is None or age > a.max_age:
                d.need(f"{bot}: check failed or no current digest. Verify before relying on results.")
                continue
        att = data.get("attention", [])
        d.note(f"{bot}: {len(att)} item(s)") if False else None
        for x in att[:a.per_bot]:
            d.need(f"[{bot}] {x}")
        if len(att) > a.per_bot:
            d.need(f"[{bot}] +{len(att) - a.per_bot} more")
        for x in data.get("actions", [])[:1]:
            d.do(f"[{bot}] {x}")
    d.print(max_items=40)


if __name__ == "__main__":
    main()
