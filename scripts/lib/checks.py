"""Shared helpers for the per-bot check_<bot>.py entry points.

A check reads the latest saved JSON of each script when it is fresh enough, and only re-runs the
script (as a subprocess, read-only scripts only) when the data is missing or older than allowed.
Paid scripts (map_grid, keyword_volumes) are never run from a check. Gmail triage only dry-runs.
"""
import glob
import json
import os
import subprocess
import sys
import time
from datetime import datetime

from .common import DATA, ROOT, UK, redact, save_json, uk_today

PY = sys.executable
SCRIPTS = os.path.join(ROOT, "scripts")
NEVER_RUN = {"map_grid.py", "keyword_volumes.py"}


def latest(script, slug="_all"):
    """(data, age_hours) for the newest saved JSON, or (None, None)."""
    files = glob.glob(os.path.join(DATA, script, slug, "*.json"))
    if not files:
        return None, None
    f = max(files, key=os.path.getmtime)
    try:
        with open(f, encoding="utf-8") as stream:
            return json.load(stream), (time.time() - os.path.getmtime(f)) / 3600
    except Exception:
        return None, None


def run(script_file, *args, timeout=900):
    """Run a read-only script; returns (ok, last lines of output)."""
    if script_file in NEVER_RUN:
        return False, [f"{script_file} costs money; not run from a check"]
    if script_file == "gmail_triage.py" and "--apply" in args:
        return False, ["gmail_triage --apply is never run from a check"]
    try:
        p = subprocess.run([PY, os.path.join(SCRIPTS, script_file), *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, redact(p.stdout + p.stderr).strip().splitlines()
    except subprocess.TimeoutExpired:
        return False, [f"{script_file} timed out after {timeout}s"]


def fresh(script, slug="_all", max_age_h=24, run_args=None, file=None):
    """Latest data if younger than max_age_h, otherwise run the script once and read again."""
    data, age = latest(script, slug)
    if data is not None and age <= max_age_h:
        return data, age, None
    if run_args is None:
        return data, age, None
    ok, out = run(file or f"{script}.py", *run_args)
    data2, age2 = latest(script, slug)
    return (data2, age2, None) if data2 is not None and (age2 or 99) < (age or 1e9) else (data, age, (out[-1] if out else "failed"))


class Digest:
    def __init__(self, bot):
        self.bot, self.attention, self.actions, self.info, self.stale = bot, [], [], [], []

    def need(self, text):
        self.attention.append(text)

    def do(self, text):
        if text not in self.actions:
            self.actions.append(text)

    def note(self, text):
        self.info.append(text)

    def age(self, label, hours):
        if hours is None:
            self.stale.append(f"{label}: no data")
        elif hours > 24 * 8:
            self.stale.append(f"{label}: {hours / 24:.0f} days old")

    def print(self, max_items=8):
        now = datetime.now(UK).strftime("%a %d %b %H:%M")
        print(f"== {self.bot} check, {now} UK ==")
        for x in self.info[:4]:
            print(f"  {x}")
        print(f"Needs attention ({len(self.attention)}):" if self.attention else "Needs attention: nothing")
        for x in self.attention[:max_items]:
            print(f"  - {x}")
        if len(self.attention) > max_items:
            print(f"  ...and {len(self.attention) - max_items} more (see saved JSON)")
        if self.actions:
            print("Next actions:")
            for x in self.actions[:5]:
                print(f"  > {x}")
        if self.stale:
            print("Data gaps: " + "; ".join(self.stale[:4]))
        slug = "check_" + self.bot.lower().replace(" & ", "_").replace(" ", "_")
        save_json(slug, "_all", {"bot": self.bot, "attention": self.attention, "actions": self.actions, "info": self.info, "stale": self.stale})


def py_path():
    sys.path.insert(0, SCRIPTS)
