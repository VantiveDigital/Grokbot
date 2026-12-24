#!/usr/bin/env python3
"""Acquisition intelligence, offline release candidate. No network, no sending, no budget changes.

  python scripts/acquisition.py replay --fixture tests/fixtures/acquisition [--store DIR]
  python scripts/acquisition.py reconcile --offline [--as-of 2026-12-14] [--snapshot PATH]
  python scripts/acquisition.py shadow-events --offline [--as-of D] [--snapshot PATH]
  python scripts/acquisition.py brief --offline [--as-of D] [--occurred-before D] [--snapshot PATH] [--no-save]
  python scripts/acquisition.py ops-items --offline [--snapshot PATH]   | python scripts/wake.py ops
  python scripts/acquisition.py schema

--as-of takes a UK date, meaning everything known by the end of that day, or a full instant with an offset.
Without it the snapshot's own default_as_of is used, so the same snapshot always gives the same answer.
--occurred-before restates an earlier period using what is known at --as-of. Both runs are kept.
Snapshots default to the newest file in <VANTIVE_PRIVATE_DIR>/data/acquisition/snapshots/ (never in Git).
Runs go to <VANTIVE_PRIVATE_DIR>/data/acquisition/runs/<run_id>/ and are never overwritten.
--offline is accepted for clarity. Every command is offline whether or not it is passed.
Exit codes: 0 complete and quiet, 3 review, 1 incomplete or error. stdout is JSON.
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import date, datetime, time, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.acquisition import config, decision, engine, export, guard, schemas, sources  # noqa: E402
from lib.common import DATA, ROOT, redact  # noqa: E402
from lib.local_seo.util import UK, EngineError, code_revision, iso, parse_instant, sha256_of  # noqa: E402

HOME = os.path.join(DATA, "acquisition")


def cutoff(text):
    """A plain UK date means the end of that day, as an exclusive instant. Clock changes are respected."""
    if text is None:
        return None
    if len(text) == 10:
        return iso(datetime.combine(date.fromisoformat(text) + timedelta(days=1), time(), UK))
    return iso(parse_instant(text))


def snapshot_path(a):
    if a.snapshot:
        return a.snapshot
    folder = os.path.join(HOME, "snapshots")
    files = sorted(f for f in os.listdir(folder) if f.endswith(".json")) if os.path.isdir(folder) else []
    if not files:
        raise EngineError("no saved snapshot; pass --snapshot PATH")
    return os.path.join(folder, files[-1])


def calculate(path, as_of, occurred, cfg):
    case = sources.load(path)
    known = cutoff(as_of) or case.get("default_as_of")
    if not known:
        raise EngineError("pass --as-of: the snapshot has no default")
    result, events = engine.run(case, cfg, known, cutoff(occurred))
    return case, result, events


def save(case, result, events, cfg, root):
    files, manifest = export.build_files(case, result, events, cfg, code_revision(ROOT), {"snapshot": sha256_of(case)})
    return manifest, export.RunStore(root).save(files, manifest)


def exit_code(result):
    if result["status"] != "complete":
        return 1
    return 0 if result["decision"]["first_reason"] == "nothing_to_decide" else 3


def show(value):
    print(json.dumps(value, indent=2, ensure_ascii=False))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["replay", "reconcile", "shadow-events", "brief", "ops-items", "schema"])
    p.add_argument("--fixture")
    p.add_argument("--snapshot")
    p.add_argument("--as-of")
    p.add_argument("--occurred-before")
    p.add_argument("--config")
    p.add_argument("--store")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--no-save", action="store_true")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        with guard.no_network():
            return run(a)
    except Exception as exc:  # short and redacted: a traceback could carry a record
        message = f"{type(exc).__name__}: {exc}" if isinstance(exc, (EngineError, ValueError, guard.NetworkBlocked)) else type(exc).__name__
        print(redact(message)[:300], file=sys.stderr)
        show({"status": "error", "error": type(exc).__name__})
        return 1


def run(a):
    if a.command == "schema":
        show({t: {f: {"type": k, "required": bool(n)} for f, (k, n) in s.items()} for t, s in schemas.ROWS.items()})
        return 0
    cfg = config.load(json.load(open(a.config, encoding="utf-8")) if a.config else None)
    if a.command == "replay":
        if not a.fixture:
            raise EngineError("pass --fixture DIR")
        case, first, events = calculate(a.fixture, a.as_of, a.occurred_before, cfg)
        with tempfile.TemporaryDirectory() as scratch:
            root = a.store or scratch
            man, one = save(case, first, events, cfg, root)
            _, again, ev2 = calculate(a.fixture, a.as_of, a.occurred_before, cfg)
            man2, two = save(case, again, ev2, cfg, root)
        show({"status": first["status"], "run_id": man["run_id"], "funnel": first["funnel"], "money": first["money"],
              "attribution": first["attribution"]["coverage"], "decision": first["decision"],
              "stable": man["content_hash"] == man2["content_hash"] and not two["written"], "stored": one["run_dir"] if a.store else None})
        return exit_code(first)
    case, result, events = calculate(snapshot_path(a), a.as_of, a.occurred_before, cfg)
    if a.command == "reconcile":
        show({"status": result["status"], "known_before": result["known_before"], "window": result["window"], "delivery": result["delivery"],
              "ads": result["ads"], "lead_paths": result["lead_paths"], "form_comparison": result["form_comparison"], "identity": result["identity"],
              "attribution": result["attribution"]["coverage"]})
    elif a.command == "shadow-events":
        show({"status": result["status"], "known_before": result["known_before"], **events})
    elif a.command == "ops-items":
        show(dict(decision.ops_items(result), gaps=result["decision"]["missing_inputs"]))
        return 0
    else:
        man, saved = (None, None) if a.no_save else save(case, result, events, cfg, a.store or HOME)
        show({"status": result["status"], "run_id": man and man["run_id"], "stored": saved and saved["run_dir"], "written": saved and saved["written"],
              "decision": result["decision"], "brief": export.brief_md(case, result, events)})
    return exit_code(result)


if __name__ == "__main__":
    raise SystemExit(main())
