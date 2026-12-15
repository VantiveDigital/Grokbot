#!/usr/bin/env python3
"""Local SEO intelligence engine, offline release candidate. No network, no spend, no sending.

  python scripts/local_seo.py build     --client SLUG | --all [--cases DIR]   (saved toolkit files to case files)
  python scripts/local_seo.py plan      --case PATH | --client SLUG|demo [--as-of ISO]
  python scripts/local_seo.py compare   --case PATH | --client SLUG [--as-of ISO]
  python scripts/local_seo.py brief     --case PATH | --client SLUG [--as-of ISO] [--no-save]
  python scripts/local_seo.py replay    --fixture DIR [--store DIR]
  python scripts/local_seo.py portfolio [--cases DIR] [--as-of ISO]
  python scripts/local_seo.py care-items [--cases DIR] [--as-of ISO]   | python scripts/wake.py care

Cases live in <VANTIVE_PRIVATE_DIR>/data/local_seo_cases/<slug>/case.json (ignored, never in Git).
Results go to <VANTIVE_PRIVATE_DIR>/data/local_seo/<slug>/runs/<run_id>/ and are never overwritten.
Exit codes: 0 nothing to act on, 3 review, 1 incomplete (held identity, unreadable case, or error).
stdout is JSON. stderr carries short redacted diagnostics.
"""
import argparse
import json
import os
import socket
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.common import DATA, ROOT, redact  # noqa: E402
from lib.local_seo import config as cfgmod  # noqa: E402
from lib.local_seo import adapters, casebuild, engine, export, identity  # noqa: E402
from lib.local_seo.util import EngineError, code_revision, iso  # noqa: E402

CASES = os.path.join(DATA, "local_seo_cases")
STORE = os.path.join(DATA, "local_seo")
DEMO = os.path.join(ROOT, "tests", "fixtures", "seo", "roofing", "fellside-roofing")  # synthetic


class NetworkBlocked(RuntimeError):
    pass


@contextmanager
def no_network():
    """Every socket connection fails while the engine runs."""
    real_connect, real_create = socket.socket.connect, socket.create_connection

    def refuse(*_a, **_k):
        raise NetworkBlocked("network access is blocked in offline mode")
    socket.socket.connect = refuse
    socket.create_connection = refuse
    try:
        yield
    finally:
        socket.socket.connect, socket.create_connection = real_connect, real_create


def load_cfg(path):
    if not path:
        return cfgmod.load()
    with open(path, encoding="utf-8") as f:
        return cfgmod.load(json.load(f))


def case_path(a):
    if a.case:
        return a.case
    if a.client == "demo":
        return DEMO
    if a.client:
        if not all(ch.isalnum() or ch == "-" for ch in a.client):
            raise EngineError("client slug must be letters, numbers and hyphens")
        return os.path.join(CASES, a.client)
    raise EngineError("pass --case PATH or --client SLUG")


def run_one(path, as_of, cfg, store, save=True, collisions=None):
    case = adapters.load_case(path)
    as_of = as_of or case.get("as_of") or iso(datetime.now(timezone.utc))
    tenant = (case.get("registry") or {}).get("tenant")
    previous = store.latest(tenant, before=as_of) if (store and tenant) else None
    history = None
    if previous:
        history = {"sources_present": sorted(n for n, s in (previous.get("sources") or {}).items()
                                             if s["status"] in ("ok", "stale"))}
        if previous.get("portfolio"):
            history["plan_portfolio"] = {"as_of": previous["as_of"], "portfolio": previous["portfolio"]}
    result = engine.run_case(case, as_of, cfg, history, case.get("approval"), (collisions or {}).get(tenant))
    preview = export.client_preview(result, cfg, (case.get("sources") or {}).get("enquiry_trends") and
                                    case["sources"]["enquiry_trends"].get("this_period"),
                                    case.get("delivery_evidence"))
    brief = export.brief_markdown(result, preview)
    man = export.manifest(result, case, cfgmod.config_hash(cfg), code_revision(ROOT), result["as_of"], previous)
    saved = store.save(result, man, preview, brief, export.map_svg(result, preview)) if (save and store) else {"written": False}
    digest = export.changed_digest(result, previous)
    return result, preview, man, saved, digest


def summary(result, preview, man, saved, digest):
    d = result.get("decisions") or {}
    pr = d.get("primary") or {}
    return {"tenant": result["tenant"], "status": result["status"], "run_id": man["run_id"],
            "anchor": ((result.get("portfolio") or {}).get("anchor") or {}).get("text"),
            "primary_action": pr.get("action"), "action_kind": pr.get("kind"), "gaps": result.get("gaps"),
            "plan_estimate_usd": (result.get("plan") or {}).get("estimate_usd"),
            "client_preview": preview.get("text"), "changed": digest, "stored": saved.get("run_dir"),
            "written": saved.get("written")}


def exit_code(results):
    if any(r is None or r["status"] == "held" for r in results):
        return 1
    if any((r.get("decisions") or {}).get("primary", {}) and r["decisions"]["primary"].get("kind") != "observe"
           or r["status"] != "complete" for r in results):
        return 3
    return 0


def collisions_in(directory):
    """{tenant: [reasons]} for verified ids claimed by more than one tenant in this folder."""
    cases = []
    for path in iter_cases(directory):
        try:
            cases.append(adapters.load_case(path))
        except Exception:
            continue  # reported by its own run
    return identity.portfolio_collisions(cases)


def iter_cases(directory):
    if not os.path.isdir(directory):
        return []
    return sorted(os.path.join(directory, d) for d in os.listdir(directory)
                  if os.path.exists(os.path.join(directory, d, "case.json")))


def build_cases(a, cfg):
    if bool(a.client) == a.all:
        raise EngineError("pass --client SLUG or --all")
    now, rows = a.as_of or iso(datetime.now(timezone.utc)), []
    for c in clients.active() if a.all else [clients.get(a.client)]:
        try:
            case = casebuild.build(c, DATA, now, cfg)
            casebuild.write(case, a.cases)
            rows.append({"client": c["slug"], "status": "built", "sources": sorted(case["sources"]),
                         "files_read": len(case["build"]["inputs"]), "notes": case["build"]["notes"]})
        except Exception as exc:  # one failed client never hides the rest
            rows.append({"client": c["slug"], "status": "failed", "error": redact(f"{type(exc).__name__}: {exc}")[:200]})
    print(json.dumps({"cases": rows}, indent=2))
    return 1 if not rows or any(r["status"] == "failed" for r in rows) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["build", "plan", "compare", "brief", "replay", "portfolio", "care-items"])
    ap.add_argument("--case")
    ap.add_argument("--client")
    ap.add_argument("--all", action="store_true", help="build: every active client")
    ap.add_argument("--fixture")
    ap.add_argument("--cases", default=CASES)
    ap.add_argument("--store", help="results folder (default: private data/local_seo; replay uses a temporary one)")
    ap.add_argument("--as-of")
    ap.add_argument("--config")
    ap.add_argument("--offline", action="store_true", default=True, help="always on; there is no online mode")
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args(argv)
    try:
        cfg = load_cfg(a.config)
        with no_network():
            if a.command == "build":
                return build_cases(a, cfg)
            if a.command in ("plan", "compare", "brief"):
                path = case_path(a)
                demo = path == DEMO
                store = export.RunStore(a.store or (tempfile.mkdtemp(prefix="local_seo_demo_") if demo else STORE))
                clash = collisions_in(os.path.dirname(os.path.abspath(path)))
                result, preview, man, saved, digest = run_one(path, a.as_of, cfg, store,
                                                              save=(a.command == "brief" and not a.no_save),
                                                              collisions=clash)
                if a.command == "plan":
                    out = {"tenant": result["tenant"], "status": result["status"], "portfolio": result.get("portfolio"),
                           "plan": result.get("plan"), "gaps": result["gaps"]}
                elif a.command == "compare":
                    out = {"tenant": result["tenant"], "status": result["status"], "measurements": result.get("measurements")}
                else:
                    out = summary(result, preview, man, saved, digest)
                print(json.dumps(out, indent=2))
                return exit_code([result])
            directory = a.fixture if a.command == "replay" else a.cases
            if not directory:
                raise EngineError("pass --fixture DIR")
            tmp = None
            if a.command == "replay" and not a.store:
                tmp = tempfile.mkdtemp(prefix="local_seo_replay_")
            store = export.RunStore(a.store or tmp or STORE)
            clashes = collisions_in(directory)
            results, rows = [], []
            for path in iter_cases(directory):
                try:
                    r, p, m, s, dg = run_one(path, a.as_of, cfg, store, save=a.command != "care-items",
                                             collisions=clashes)
                    results.append(r)
                    rows.append(summary(r, p, m, s, dg))
                except Exception as exc:  # one failed client never hides the rest
                    results.append(None)
                    rows.append({"case": os.path.basename(path), "status": "failed",
                                 "error": redact(f"{type(exc).__name__}: {exc}")[:200]})
                    print(redact(f"{os.path.basename(path)}: {type(exc).__name__}: {exc}")[:300], file=sys.stderr)
            if a.command == "care-items":
                print(json.dumps(export.care_items([r for r in results if r])))
                return 1 if any(r is None for r in results) else 0
            print(json.dumps({"store": store.root, "cases": rows}, indent=2))
            if not results:
                return 1
            return exit_code(results)
    except Exception as exc:
        print(redact(f"incomplete: {type(exc).__name__}: {exc}")[:300], file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
