"""Private run folder: written once, checked for personal data, then pointed at only if complete."""
import csv
import io
import json
import os
import re
import shutil

from lib.local_seo.util import EngineError, atomic_write_json, sha256_of, write_text_atomic

from . import DEFINITIONS_VERSION, ENGINE_VERSION, SCHEMA_VERSION
from .creative import experiments_md

PERSONAL = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}"),
    "uk_phone": re.compile(r"(?<![\w.])(?:\+44|0044|0)[ -]?[1-9](?:[ -]?\d){8,9}(?!\w)"),
    "click_id": re.compile(r"\bfb\.[0-2]\.\d{10,}\.|fbclid", re.I),
    "token": re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_\w+|\bpit-[0-9a-f-]{20,}|\bEAA[A-Za-z0-9]{30,}|postgres(?:ql)?://"),
}


def personal_data(text):
    """Names of the kinds of private data found. Never returns the data itself."""
    return sorted(k for k, p in PERSONAL.items() if p.search(text))


def pounds(minor):
    return "unknown" if minor is None else f"{'-' if minor < 0 else ''}£{abs(minor) / 100:,.2f}"


NEEDED = {"contribution_hurdle_minor": "lowest profit per client worth buying", "payback_horizon_days": "how long Nik will wait to earn the ad cost back",
          "media_limit_inputs": "margin and payment share per client", "setup_capacity": "free setup slots", "spend_cap": "monthly spend cap",
          "spend_in_cap_period": "spend so far in the cap period", "service_health": "open client service failures", "split_test_list": "split test list"}


def num(v):
    return "unknown" if v is None else str(v)


def attribution_csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["unit", "unit_kind", "status", "first_request_at", "forms", "contacts", "channel", "level", "ad", "reason", "assists", "conflicting_touches"])
    for r in rows:
        w.writerow([r["unit"], r["unit_kind"], r["status"], r["first_request_at"], r["forms"], len(r["contacts"]), r["channel"] or "",
                    r["level"] or "", r["ad"] or "", r["reason"], "|".join(r["assists"]), r.get("conflicting_touches", "")])
    return buf.getvalue()


def brief_md(case, result, events):
    d, f, m, dl, cv = (result[k] for k in ("decision", "funnel", "money", "delivery", "attribution"))
    cv, labels = cv["coverage"], {a["ad"]: a.get("label") or a["ad"] for a in case.get("ads") or []}
    w, ag = result["window"], result["aggregates"] or {}
    out = [f"# Acquisition brief, known before {result['known_before'][:16]} UTC", ""]
    if case.get("synthetic"):
        out += ["**Synthetic test data. Not VANTIVE's figures.**", ""]
    out += ["## Recommendation", "",
            f"**{'Urgent. ' if d['urgent'] else ''}{'Hold the budget where it is.' if d['decision'] == 'hold' else 'A budget review is possible.'}** {d['action']}", "",
            f"- Next review: {d['next_review']}. This expires {d['expires']}.",
            "- Holding back: " + (", ".join(b["blocker"].replace("_", " ") for b in d["blockers_in_order"]) or "nothing") + ".",
            "- Still needed: " + (", ".join(NEEDED.get(x, x) for x in d["missing_inputs"]) or "nothing") + ".",
            f"- Best ad: {d['ad_winner_note']}."]
    if d["ceiling_minor"] is not None:
        out.append(f"- Ceiling for the period: {pounds(d['ceiling_minor'])}. A limit, not a target.")
    out += [f"- {n}" for n in d["notes"]]
    out += ["", "## Evidence", "",
            f"- Spend {w['from']} to {dl['newest_day']}: {pounds(dl['spend_minor'])}. Control total {pounds(dl['control_minor'])}, difference {pounds(dl['control_delta_minor'])}.",
            f"- Days with delivery: {dl['days_with_delivery']} of {dl['days_expected']}. Gaps: {', '.join(dl['gaps']) or 'none'}."]
    for name, p in (result["lead_paths"] or {}).items():
        out.append(f"- {name.replace('_', ' ')}: {pounds(p['spend_minor'])}, {num(p['platform_leads'])} platform leads, {pounds(p['cost_per_platform_lead_minor'])} each.")
    fc = result["form_comparison"]
    if fc:
        out.append(f"- Platform leads against tagged forms by day: net {fc['net']:+d}, {fc['absolute']} apart in total over {fc['disagreeing_days']} days. A close total does not mean the same people.")
        if fc.get("website_only"):
            same = fc["website_only"]
            out.append(f"- Leaving out {same['platform_leads_left_out']} leads from forms on Meta itself: net {same['net']:+d}, {same['absolute']} apart over {same['disagreeing_days']} days.")
    if f["new_units"] is None:
        out.append("- New businesses, fit, signups and payers per ad: unknown. The snapshot has no record per person.")
    else:
        fit = f["fit"] or {}
        out += [f"- Forms {f['raw_requests']}, new contacts {f['new_contacts']}, new businesses {f['new_businesses']}, contacts not yet tied to a business {f['unresolved_contacts']}, returning {f['returning_businesses']}.",
                f"- Fit: {num(fit.get('verified'))} confirmed, {num(fit.get('poor'))} poor, {num(fit.get('unknown'))} unknown.",
                f"- Signed {num(f['signed'])}, first service payers {num(f['first_service_payers'])}, not yet due {f['service_not_due']}, past first due date and grace {f['mature_signups']}.",
                f"- Enquiries tied to an ad: {cv['ad_linked']} of {cv['meta']}.",
                f"- Media cost per new business {pounds(m['cost_per_new_business_minor'])}, per payer so far {pounds(m['observed_paid_media_cac_minor'])} (media only, provisional).",
                f"- Cash: service {pounds(m['service_gross_minor'])}, setup {pounds(m['setup_gross_minor'])}, refunds {pounds(m['refunds_minor'])}, net {pounds(m['net_minor'])}. Contribution {pounds(m['contribution_minor'])}."]
    if ag.get("notes"):
        out += [f"- {n}" for n in ag["notes"]]
    out += ["", "## Ads (delivery only, not ranked)", "", "| Ad | Spend | Impressions | Link clicks | Landing views | Platform leads | Last day |", "| --- | --- | --- | --- | --- | --- | --- |"]
    out += [f"| {labels[a]} | {pounds(x['spend_minor'])} | {num(x['impressions'])} | {num(x['link_clicks'])} | {num(x['landing_views'])} | {num(x['leads'])} | {x['last_day']} |" for a, x in sorted(result["ads"].items())]
    s = events["summary"]
    if s["rows"]:
        out += ["", "## Events sent to Meta, checked against evidence", ""] + [f"- {k.replace('_', ' ')}: {v}" for k, v in s["categories"].items()] + ["- Nothing was sent by this check."]
    if d["scenario"]:
        sc = d["scenario"]
        out += ["", "## Scenario", "", f"- {pounds(sc['spend_minor'])} could bring {sc['setups']['low']} to {sc['setups']['high']} setups. Open slots: {num(sc['open_slots'])}."]
    out += ["", "## What could change this", ""] + [f"- {b}" for b in dict.fromkeys(decision_text(d))]
    return "\n".join(out) + "\n"


def decision_text(d):
    from .decision import ACTION
    return [ACTION[b["blocker"]] for b in d["blockers_in_order"]] or ["New evidence at the next review."]


def build_files(case, result, events, cfg, code_rev, engine_inputs):
    files = {"funnel.json": {k: v for k, v in result.items() if k != "attribution"} | {"attribution_coverage": result["attribution"]["coverage"], "attribution_sensitivity": result["attribution"]["sensitivity"]},
             "attribution.csv": attribution_csv(result["attribution"]["rows"]), "event_diff.json": events,
             "experiments.md": experiments_md(case, result), "brief.md": brief_md(case, result, events)}
    texts = {n: v if isinstance(v, str) else json.dumps(v, sort_keys=True, ensure_ascii=False) for n, v in files.items()}
    found = {n: personal_data(t) for n, t in texts.items()}
    if any(found.values()):
        raise EngineError("refused to save: private data found in " + ", ".join(f"{n} ({'/'.join(k)})" for n, k in found.items() if k))
    content = sha256_of(texts)
    key = {"snapshot": engine_inputs["snapshot"], "cfg": cfg, "known": result["known_before"], "occurred": result["occurred_before"], "code": code_rev, "v": ENGINE_VERSION}
    manifest = {"schema_version": SCHEMA_VERSION, "engine_version": ENGINE_VERSION, "definitions_version": DEFINITIONS_VERSION,
                "run_id": f"{result['known_before'][:10].replace('-', '')}_{result['mode']}_{sha256_of(key)[:12]}", "status": result["status"], "mode": result["mode"],
                "known_before": result["known_before"], "occurred_before": result["occurred_before"], "window": result["window"],
                "synthetic": bool(case.get("synthetic")), "sources": result["sources"], "input_hashes": engine_inputs, "config": cfg, "code_revision": code_rev,
                "file_hashes": {n: sha256_of(t) for n, t in sorted(texts.items())}, "content_hash": content,
                "costs": {"network_requests": 0, "model_calls": 0, "spend_minor": 0}}
    return files, manifest


class RunStore:
    """<root>/runs/<run_id>/ is written once. latest_success.json moves only for a complete run."""

    def __init__(self, root):
        self.root = root

    def save(self, files, manifest):
        final = os.path.join(self.root, "runs", manifest["run_id"])
        if os.path.exists(final):
            with open(os.path.join(final, "manifest.json"), encoding="utf-8") as f:
                old = json.load(f)
            if old["content_hash"] != manifest["content_hash"]:
                raise EngineError("that run already exists with different content; refusing to overwrite")
            return {"run_dir": final, "written": False}
        tmp = final + ".partial-tmp"
        if os.path.exists(tmp):
            shutil.rmtree(tmp)  # our own unfinished folder from an interrupted run
        for name, body in {**files, "manifest.json": manifest}.items():
            path = os.path.join(tmp, name)
            write_text_atomic(path, body) if isinstance(body, str) else atomic_write_json(path, body)
        os.replace(tmp, final)
        index = os.path.join(self.root, "latest_success.json")
        newest = ""
        if os.path.exists(index):
            with open(index, encoding="utf-8") as f:
                newest = json.load(f)["known_before"]
        if manifest["status"] == "complete" and manifest["known_before"] >= newest:
            atomic_write_json(index, {"run_id": manifest["run_id"], "known_before": manifest["known_before"]})
        return {"run_dir": final, "written": True}
