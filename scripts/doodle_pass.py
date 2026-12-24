"""Private decision checks for the existing morning routine. No model calls or sends."""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from lib.common import DATA, UK

HERE = Path(__file__).resolve().parent
DEADLINE = None


def run(script, *args, timeout=35):
    if DEADLINE is not None:
        timeout = min(timeout, DEADLINE - time.monotonic())
        if timeout < 1:
            raise TimeoutError()
    p = subprocess.run([sys.executable, str(HERE / (script + ".py")), *map(str, args)],
                       cwd=HERE.parent, capture_output=True, timeout=timeout,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if p.returncode not in (0, 3):
        raise RuntimeError(script)
    return p.stdout.decode("utf-8").strip()


def items(script, *args):
    result = json.loads(run(script, *args))
    if not isinstance(result["items"], list) or result.get("truncated"):
        raise ValueError(script)
    return result


def finance(root, now):
    files = sorted((root / "finance" / "snapshots").glob("*.json"))
    if not files:
        raise FileNotFoundError()
    raw = json.loads(files[-1].read_text(encoding="utf-8"))
    stamp = datetime.fromisoformat(raw["default_as_of"].replace("Z", "+00:00"))
    if not stamp.tzinfo:
        stamp = stamp.replace(tzinfo=UK)
    if not raw.get("schema") or raw.get("synthetic") or not timedelta() <= now - stamp <= timedelta(hours=48):
        raise ValueError("stale or synthetic")
    return items("finance_intel", "ops-items", "--offline", "--snapshot", files[-1])


def acquisition(now):
    day = now.date()
    path = run("acquisition_snapshot", "--from", day - timedelta(days=28),
               "--to", day - timedelta(days=1), timeout=105)
    return items("acquisition", "ops-items", "--offline", "--snapshot", path)


def roster():
    from pilot_checks import read
    rows = read("select distinct slug from clients where status='active' order by slug", ())
    names = [row["slug"] for row in rows if row["slug"] not in
             {"local-plumber", "tarbuck-and-son-window-and-exterior-cleaning"}]
    if not names or not all(re.fullmatch(r"[a-zA-Z0-9_-]+", n) for n in names):
        raise ValueError("roster")
    return names


def care(names):
    import client_success as cs
    rows, gaps = [], []
    for name in names:
        try:
            run("collect_evidence", "--client", name, timeout=90)
            record = cs.record(name)
            cs.save(record)
            rows.append(record)
            if record["held"]:
                gaps.append(name)
        except Exception:
            gaps.append(name)
    return dict(cs.success.wake_items(rows), gaps=gaps)


def seo(names, folder):
    gaps = []
    folder.mkdir(parents=True, exist_ok=False)
    for name in names:
        try:
            run("local_seo", "build", "--client", name, "--cases", folder)
        except Exception:
            gaps.append(name)
    if len(gaps) == len(names):
        raise RuntimeError("missing cases")
    result = dict(items("local_seo", "care-items", "--cases", folder), gaps=gaps)
    try:
        from pilot_checks import read
        from priority_review import weekly_review
        result["priorities"] = weekly_review(names, read)
        gaps.extend(n for n in names if len(result["priorities"].get(n, [])) != 5 and n not in gaps)
    except Exception:
        gaps.append("priority data unavailable")
    return result


def check(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:
        return {"blocked": type(exc).__name__}


def collect(now, root, since, weekly):
    from onboarding_readiness import readiness
    result = {
        "onboarding": check(readiness),
        "calls": check(items, "morning_calls"),
        "sales": check(items, "pilot_checks", "sales"),
        "forms": check(items, "pilot_checks", "forms", "--since", since.isoformat()),
        "finance": check(finance, root, now),
    }
    if result["calls"].get("wins_verified") is not True:
        result["calls"]["blocked"] = "verify wins in GHL"
    if weekly:
        result["ads"] = check(acquisition, now)
        try:
            names = roster()
        except Exception:
            result["care"] = result["seo"] = {"blocked": "active roster unavailable"}
        else:
            result["care"] = check(care, names)
            result["seo"] = check(seo, names, root / "doodle" / now.strftime("cases-%Y%m%d-%H%M%S"))
    return result


def checkin(now, results):
    """Only counts and freshness. Never copy tool output, names, notes or error text."""
    checks = {}
    for key in ("calls", "sales", "forms", "onboarding", "finance", "ads", "care", "seo"):
        if key not in results:
            continue
        block = results[key]
        valid = isinstance(block, dict) and isinstance(block.get("items"), list)
        if not valid or block.get("blocked"):
            checks[key] = {"status": "blocked", "items": 0}
        else:
            partial = block.get("gaps") or block.get("truncated")
            checks[key] = {"status": "partial" if partial else "checked",
                           "items": len(block["items"])}
    return json.dumps({"at": now.isoformat(), "checks": checks}, separators=(",", ":"))


def morning(now, root):
    folder = root / "doodle"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    day = now.date().isoformat()
    with closing(sqlite3.connect(folder / "runs.sqlite", timeout=2)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS runs(day TEXT PRIMARY KEY, stamp TEXT, payload TEXT)")
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT stamp,payload FROM runs ORDER BY day DESC LIMIT 8").fetchall()
        if old and old[0][0][:10] >= day:
            return "Already checked. Use the existing private record."
        prior = [(datetime.fromisoformat(t), json.loads(p)) for t, p in old]
        since = now - timedelta(days=2)
        if prior:
            last, payload = prior[0]
            since = datetime.fromisoformat(payload["forms"]["since"]) if "blocked" in payload["forms"] else last
        weekly = not any("care" in p and (now.date()-t.date()).days < 7 for t,p in prior)
        results = collect(now, root, since, weekly)
        results["forms"]["since"] = since.isoformat()
        notes = []
        for key, block in results.items():
            before = next((p[key] for _, p in prior if key in p), {})
            if block.get("blocked") or block.get("gaps"):
                notes.append(key + " incomplete")
            previous = before.get("items", [])
            changes = [i for i in block.get("items", []) if key == "calls" or i not in previous]
            if changes:
                notes.append(f"{key} {len(changes)} to verify")
                if key == "onboarding":
                    for item in changes:
                        if re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", item["slug"]):
                            notes.append(item["slug"] + " " + ", ".join(item["checks"]))
        db.execute("INSERT INTO runs VALUES (?,?,?)", (day, now.isoformat(), json.dumps(results)))
        summary = ", ".join(notes) or "No changed items in today's checks"
        return summary + "\nGROUNDWORK_CHECK_V1 " + checkin(now, results)


if __name__ == "__main__":
    os.umask(0o077)
    root = Path(DATA)
    if sys.argv[1:] in (["--latest"], ["--checkin"]):
        with closing(sqlite3.connect((root / "doodle" / "runs.sqlite").resolve().as_uri()+"?mode=ro", uri=True)) as db:
            stamp, payload = db.execute("SELECT stamp,payload FROM runs ORDER BY day DESC LIMIT 1").fetchone()
            if sys.argv[1:] == ["--checkin"]:
                at = datetime.fromisoformat(stamp)
                if at.date() != datetime.now(UK).date():
                    sys.exit("No check-in for today")
                print(checkin(at, json.loads(payload)))
            else:
                print(json.dumps({"checked": stamp, "checks": json.loads(payload)}))
    elif len(sys.argv) == 1:
        DEADLINE = time.monotonic() + 220
        print(morning(datetime.now(UK), root))
    else:
        sys.exit("Use no arguments, --latest or --checkin")
