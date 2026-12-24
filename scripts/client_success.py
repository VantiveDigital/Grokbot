#!/usr/bin/env python3
"""Private client records, call briefs, unsent drafts and the exceptions list. Offline.

Reads <private>/data/evidence/<slug>/*.json (newest), plus optional
<private>/data/labels/<slug>.json and <private>/data/promises/<slug>.json.
Writes under <private>/data/client_success/. <private> is VANTIVE_PRIVATE_DIR.

  python scripts/client_success.py build --client SLUG
  python scripts/client_success.py portfolio
  python scripts/client_success.py care-items | python scripts/wake.py care

Exit 0 nothing to do, 3 review, 1 incomplete (a record could not be built or is held).
"""
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import drafts, success  # noqa: E402
from lib.checks import latest  # noqa: E402
from lib.common import DATA, UK, save_json, uk_today  # noqa: E402


def optional(kind, slug, default):
    path = os.path.join(DATA, kind, f"{slug}.json")
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def record(slug, now=None):
    evidence, _ = latest("evidence", slug)
    if not evidence:
        raise ValueError(f"no evidence for {slug}")
    if (evidence.get("identity") or {}).get("slug") != slug:
        raise ValueError(f"evidence in {slug} belongs to another client")
    return success.build(evidence, optional("labels", slug, {}), optional("promises", slug, []), now)


def write(name, slug, text):
    folder = os.path.join(DATA, "client_success", slug)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{uk_today().isoformat()}-{name}.md"), "w", encoding="utf-8") as f:
        f.write(text)


def save(r):
    save_json("client_record", r["slug"], r)
    first = r["identity"].get("first_name") or "there"
    write("call-brief", r["slug"], drafts.call_brief(r, first))
    for name, make in (("monthly-draft", drafts.monthly_draft), ("fortnightly-draft", drafts.fortnightly_draft)):
        text, blockers = make(r, first)
        head = "UNSENT DRAFT. Nik reviews and sends.\n"
        head += "".join(f"BLOCKED: {b}\n" for b in blockers)
        write(name, r["slug"], head + "\n" + (text or "No client draft available.") + "\n")


def slugs():
    root = os.path.join(DATA, "evidence")
    return sorted(s for s in os.listdir(root) if os.path.isdir(os.path.join(root, s))) if os.path.isdir(root) else []


def records():
    out, failed = [], []
    for slug in slugs():
        try:
            out.append(record(slug))
        except Exception as exc:  # one bad client never stops the rest
            failed.append(f"{slug}: {type(exc).__name__}")
    return out, failed


def portfolio_text(rows, failed):
    ranked = sorted(((i, r) for r in rows for i in r["issues"]),
                    key=lambda x: (success.PRIORITY.index(x[0]["priority"]), x[1]["name"] or ""))
    lines = [f"# Exceptions, {datetime.now(UK):%a %d %b %H:%M} UK", "",
             "| Priority | Client | What | Do next |", "|---|---|---|---|"]
    lines += [f"| {i['priority']} | {r['name']} | {i['summary']} | {i['action']} |".replace("\n", " ") for i, r in ranked]
    quiet = [r["name"] for r in rows if not r["issues"]]
    if quiet:
        lines += ["", "No flags in the available checks: " + ", ".join(quiet)]
    if failed:
        lines += ["", "Could not build: " + ", ".join(failed)]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["build", "portfolio", "care-items"])
    ap.add_argument("--client")
    a = ap.parse_args()
    if a.mode == "build":
        if not a.client:
            ap.error("build needs --client")
        try:
            r = record(a.client)
        except Exception as exc:
            print(f"Incomplete: {exc}", file=sys.stderr)
            return 1
        save(r)
        print(drafts.call_brief(r, r["identity"].get("first_name") or "there"))
        return 1 if r["held"] else 3 if r["issues"] else 0
    rows, failed = records()
    if a.mode == "care-items":
        if failed:
            print("Incomplete: " + ", ".join(failed), file=sys.stderr)
        payload = success.wake_items(rows)
        for error in failed:
            slug, kind = error.rsplit(": ", 1)
            payload["items"].append(dict(ref=slug + ":build_failed", priority="data_gap", fingerprint=kind))
        print(json.dumps(payload))
        if failed or not rows:
            return 1
        return 0
    for r in rows:
        save(r)
    text = portfolio_text(rows, failed)
    write("exceptions", "_all", text)
    print(text)
    return 1 if failed or not rows else 3 if any(r["issues"] for r in rows) else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
