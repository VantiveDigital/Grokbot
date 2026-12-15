#!/usr/bin/env python3
"""Financial intelligence, offline release candidate. No network, no sending, no charges, no changes to any account.

  python scripts/finance_intel.py replay --fixture tests/fixtures/finance/finance-replay-v1.json
  python scripts/finance_intel.py reconcile --offline [--as-of 2026-12-15] [--snapshot PATH]
  python scripts/finance_intel.py forecast --offline [--weeks 13] [--snapshot PATH]
  python scripts/finance_intel.py brief --offline [--as-of D] [--occurred-before D] [--no-save]
  python scripts/finance_intel.py ops-items --offline   | python scripts/wake.py ops     (not scheduled)
  python scripts/finance_intel.py schema

--as-of takes a UK date, meaning everything known by the end of that day, or a full instant with an offset.
Without it the snapshot's own default_as_of is used, so the same snapshot always gives the same answer.
--occurred-before restates an earlier period using what is known at --as-of.
Snapshots default to the newest file in <VANTIVE_PRIVATE_DIR>/data/finance/snapshots/ (never in Git).
Runs go to <VANTIVE_PRIVATE_DIR>/data/finance/runs/<run_id>/ and are never overwritten.
Every command is offline whether or not --offline is passed. A missing snapshot is an error, never a live refresh.
Exit codes: 0 complete and quiet, 3 review, 1 incomplete or error. stdout is JSON.
"""
import argparse
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.acquisition import guard  # noqa: E402
from lib.common import DATA, ROOT, redact  # noqa: E402
from lib.finance import adapters, config, engine, publish_private, schemas  # noqa: E402
from lib.local_seo.util import EngineError, code_revision, sha256_of  # noqa: E402

HOME = os.path.join(DATA, "finance")


def cutoff(text):
    """A plain UK date means the end of that day, as an exclusive cut-off."""
    return (date.fromisoformat(text) + timedelta(days=1)).isoformat() if text and len(text) == 10 else text


def snapshot_path(a):
    if a.snapshot:
        return a.snapshot
    folder = os.path.join(HOME, "snapshots")
    files = sorted(f for f in os.listdir(folder) if f.endswith(".json")) if os.path.isdir(folder) else []
    if not files:
        raise EngineError("no saved snapshot; pass --snapshot PATH")
    return os.path.join(folder, files[-1])


def previous_rows(a):
    """The evidenced weekly rows of an earlier run, to show what got worse."""
    if not a.previous:
        return None
    with open(os.path.join(a.previous, "forecast.json"), encoding="utf-8") as f:
        return json.load(f)["cash"]["cases"]["evidenced"]["rows"]


def show(value):
    print(json.dumps(value, indent=2, ensure_ascii=False))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["replay", "reconcile", "forecast", "brief", "ops-items", "schema"])
    for name in ("--fixture", "--snapshot", "--as-of", "--occurred-before", "--config", "--store", "--previous"):
        p.add_argument(name)
    p.add_argument("--weeks", type=int, choices=range(1, 53), metavar="1-52")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--no-save", action="store_true")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        with guard.no_network():
            return run(a)
    except Exception as exc:  # short and redacted: a traceback could carry a record
        message = f"{type(exc).__name__}: {exc}" if isinstance(exc, (EngineError, guard.NetworkBlocked)) else type(exc).__name__
        print(redact(message)[:300], file=sys.stderr)
        show({"status": "error", "error": type(exc).__name__})
        return 1


def run(a):
    if a.command == "schema":
        show({t: {f: {"type": k, "required": bool(n)} for f, (k, n) in s.items()} for t, s in schemas.ROWS.items()})
        return 0
    override = {}
    if a.config:
        with open(a.config, encoding="utf-8") as f:
            override = json.load(f)
    cfg = config.load({**override, **({"horizon_weeks": a.weeks} if a.weeks else {})})
    if a.command == "replay":
        if not a.fixture:
            raise EngineError("pass --fixture PATH")
        raw = adapters.read_raw(a.fixture)
        if not adapters.is_fixture(raw):
            raise EngineError("that file is not the finance fixture")
        out, result = engine.replay(raw["inputs"], cfg, schemas.upgrade(raw))
        show({"status": "complete", "synthetic": True, "input_sha256": sha256_of(raw["inputs"]), "results": out, "bridge": result["bridge"], "actions": result["actions"]})
        return 3
    case = adapters.load(snapshot_path(a))
    result = engine.run(case, cfg, cutoff(a.as_of) or case["default_as_of"], cutoff(a.occurred_before), previous_rows(a))
    done = result["status"] == "complete"
    if a.command == "ops-items":
        show(dict(engine.ops_items(result), gaps=[k for k,v in result["sections"].items() if v["status"] != "complete"]))
        return 0
    if a.command == "forecast":
        show({"status": "complete" if not result["cash"]["blockers"] else "partial", "known_before": result["known_before"], "cash": result["cash"], "growth": result["growth"],
              "thresholds": result["thresholds"], "reinvestment": result["reinvestment"]})
        return 1 if result["cash"]["blockers"] else 3 if result["cash"]["cases"]["evidenced"]["first_breach"] else 0
    if a.command == "reconcile":
        short = [s for s in ("billing", "collections", "processor", "bank", "costs") if result["sections"][s]["gaps"]]
        result["status"], done = "partial" if short else "complete", not short  # a reconciliation is only done when every source was read
        show({k: result[k] for k in ("status", "known_before", "occurred_before", "sections", "recurring", "bridge", "invoices", "ledger", "processor", "payouts", "costs", "exceptions")})
    else:
        manifest = saved = None
        if not a.no_save:
            files, manifest = publish_private.build_files(case, result, cfg, code_revision(ROOT), sha256_of(case))
            saved = publish_private.RunStore(a.store or HOME).save(files, manifest)
        show({"status": result["status"], "run_id": manifest and manifest["run_id"], "stored": saved and saved["run_dir"], "written": saved and saved["written"],
              "doodle_preview": publish_private.digest(result), "actions": result["actions"], "sections": result["sections"]})
    return 1 if not done else 3 if result["actions"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
