#!/usr/bin/env python3
"""Research bot check (read-only, spends nothing): which clients have no tracked keywords, no search
volume data, or a missing/old map scan; DataForSEO balance. Paid runs are suggested, never started.
Usage: venv/bin/python scripts/check_research.py"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.checks import Digest, fresh, latest, run  # noqa: E402
from lib.common import uk_today  # noqa: E402



TRADE_WORD = {"skip hire": "skip hire", "removals": "removals", "plumbing and heating": "plumber", "roofing": "roofer", "wood flooring": "flooring",
              "window cleaning": "window cleaner", "painting and decorating": "painter decorator", "pressure washing": "jet washing"}


def _kw(c):
    w = TRADE_WORD.get((c.get("trade") or "").lower(), (c.get("trade") or "trade").lower())
    t = c["town"].lower()
    return f"{w} {t},{w} near me,{w}"


def main():
    d = Digest("Research")
    b, _, _ = fresh("dfs_balance", max_age_h=12, run_args=[])
    if b:
        d.note(f"DataForSEO balance ${b['balance']:.2f}")
    for c in clients.active():
        n, s = c["name"], c["slug"]
        kv, _ = latest("keyword_volumes", s)
        mg, mage = latest("map_grid", s)
        if not c.get("keywords"):
            d.need(f"{n}: no tracked keywords in clients.json")
            if c.get("town"):
                d.do(f"Volumes for {n}: keyword_volumes.py --client {s} --keywords '{_kw(c)}' --max-cost 0.10 (needs Doodle's OK)")
        elif not kv:
            d.need(f"{n}: keywords set but no search-volume data")
        if not mg:
            d.need(f"{n}: no map scan yet")
        elif mage > 24 * 35:
            d.need(f"{n}: map scan is {mage / 24:.0f} days old")
    d.note("Map scans cost ~$0.10-0.30 each (7x7); run map_grid.py --estimate-only first")
    d.print(12)


if __name__ == "__main__":
    main()
