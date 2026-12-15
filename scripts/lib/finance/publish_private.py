"""Private run folder and the one short briefing. Reuses the acquisition build's write-once store and personal data check."""
import csv
import io
import json

from lib.acquisition.export import RunStore, personal_data, pounds  # noqa: F401
from lib.local_seo.util import EngineError, sha256_of

from . import DEFINITIONS_VERSION, ENGINE_VERSION, SCHEMA_VERSION
from .money import day


def table(head, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in rows:
        # A leading =, +, @ or - in text would run as a formula in a spreadsheet.
        w.writerow(["" if v is None else "'" + v if isinstance(v, str) and v.startswith(("=", "+", "@", "-")) else v for v in r])
    return buf.getvalue()


def nice(d):
    d = day(d)
    return f"{d.day} {d:%b}"


def digest(result):
    """What Doodle would say. One action, then the figures, then what is unknown."""
    r, c, top = result["recurring"], result["cash"], (result["actions"] or [None])[0]
    out = []
    if top:
        worth = f" ({pounds(top['value_minor'])})" if top["value_minor"] else ""
        by = f" By {nice(top['deadline'])}." if top["deadline"] else ""
        out.append(f"{top['text'].rstrip('.')}{worth}.{by}")
    active = pounds(r["active_minor"]) if r["active_minor"] is not None else f"at least {pounds(r['active_known_minor'])}"
    out.append(f"Stripe shows {active} a month in active plans and {pounds(r['trial_minor'])} in trials.")
    soon = [a for a in result["actions"] if a["kind"] == "trial_soon"]
    if soon:
        out.append(f"Trials due this week: {len(soon)}, worth {pounds(sum(a['value_minor'] or 0 for a in soon))} a month, next on {nice(min(a['deadline'] for a in soon))}.")
    if result["invoices"]["open_count"]:
        out.append(f"Unpaid invoices on file: {result['invoices']['open_count']}, {pounds(result['invoices']['open_minor'])}. Check transfers before any follow-up.")
    low = c["cases"]["evidenced"]
    out.append("Cash headroom is unknown." if c["blockers"] else f"Lowest forecast balance {pounds(low['lowest_minor'])} on {nice(low['lowest_on'])}, {pounds(low['lowest_minor'] - low['reserve_minor'])} against the reserve.")
    out.append(f"Figures to the end of {nice(r['as_of_day'])}.")
    return " ".join(out)


def brief_md(case, result):
    r, b, c = result["recurring"], result["bridge"], result["cash"]
    out = [f"# Finance brief, figures to {nice(r['as_of_day'])}", ""]
    if case.get("synthetic"):
        out += ["**Synthetic test data. Not VANTIVE's figures.**", ""]
    out += [digest(result), "", "Management information only. Not statutory accounts and not a tax calculation.", "", "## Why the two monthly figures differ", "",
            "| Step | Change | Running total |", "| --- | --- | --- |"]
    out += [f"| {s['step']} | {pounds(s['change_minor'])} | {pounds(s['running_minor'])} |" for s in b["steps"]]
    out += ["", b["note"], "", "## Plans", "", "| State | Monthly value |", "| --- | --- |", f"| Active | {pounds(r['active_minor'])} |",
            f"| Active with its latest invoice paid | {pounds(r['latest_invoice_paid_minor'])} |",
            f"| Active with payment covering today's service dates | {pounds(r['service_covered_minor'])} |", f"| Active, client not matched | {pounds(r['unmatched_active_minor'])} |",
            f"| Active but set to end | {pounds(r['future_loss_minor'])} |", f"| Free trial, nothing collected | {pounds(r['trial_minor'])} |",
            f"| Past due | {pounds(r['past_due_minor'])} |", f"| Unpaid, paused or incomplete | {pounds(r['stopped_or_unpaid_minor'])} |"]
    for m, x in result["costs"]["months"].items():
        cash = result["ledger"]["cash_by_month"].get(m) or {}
        income = sum(v for k, v in cash.items() if k in ("service", "setup", "job_fee", "usage", "unallocated", "refund", "dispute", "dispute_reversal"))
        out += ["", f"## Recorded costs, {m}", "", f"- Income on file {pounds(income)}, recorded costs {pounds(x['recorded_minor'])}, gap {pounds(income - x['recorded_minor'])}. Not a verified loss.",
                f"- Possible double booking in the month: {pounds(x['possible_duplicate_minor'])}. Prepaid data use already bought as a top-up: {pounds(x['prepaid_usage_minor'])}.",
                f"- Converted at a fixed exchange rate, not the card rate: {pounds(x['converted_at_fixed_rate_minor'])}."]
        out += [f"- {k['supplier']} booked {pounds(k['booked_minor'])} against its own control {pounds(k['control_minor'])}, difference {pounds(k['difference_minor'])}." for k in x["controls"]]
    low = c["cases"]["evidenced"]
    out += ["", "## Next 13 weeks", "", f"**{c['claim']}**", "", "| Week from | In | Out | Net so far | With trials paying |", "| --- | --- | --- | --- | --- |"]
    out += [f"| {nice(a['from'])} | {pounds(a['in'])} | {pounds(a['out'])} | {pounds(a['net_so_far'])} | {pounds(t['net_so_far'])} |" for a, t in zip(low["rows"], c["cases"]["trials_convert"]["rows"])]
    out += ["", f"- Deepest point: {pounds(low['lowest_net_movement_minor'])} on {nice(low['lowest_on'])}, before any opening balance.",
            f"- Still needed: {', '.join(x.replace('_', ' ') for x in c['blockers']) or 'nothing'}.", f"- Lines that are assumptions: {', '.join(x.replace('_', ' ') for x in c['assumed_lines']) or 'none'}.",
            "", "## Getting to the next targets", "", "| Target | Gap | Extra plans |", "| --- | --- | --- |"]
    out += [f"| {pounds(t['target_minor'])} | {pounds(t['gap_minor'])} | {t['plans']} |" for t in result["thresholds"]]
    for name, g in result["growth"].items():
        hits = "; ".join(f"{pounds(int(t))} {'not reached in 12 months' if v is None else 'from ' + v['first_month']}" for t, v in g["targets"].items())
        out.append(f"- {name.replace('_', ' ')}: month 12 at {pounds(g['rows'][-1]['total_minor'])}. {hits}.")
    out += ["", "Extra plans assume nobody leaves. Scenarios other than no new sales rest on the assumptions listed in the run.", "", "## To resolve", ""]
    out += [f"- {a['text']}{' ' + pounds(a['value_minor']) + '.' if a['value_minor'] else ''}{' ' + nice(a['deadline']) + '.' if a['deadline'] else ''}" for a in result["actions"]] or ["- Nothing."]
    out += ["", "## Source gaps", ""]
    out += [f"- {s}: " + "; ".join(f"{n.replace('_', ' ')}, {why.replace('_', ' ')}" for n, why in x["gaps"].items()) for s, x in result["sections"].items() if x["gaps"]] or ["- None."]
    return "\n".join(out + [f"- {n}" for n in result["notes"]]) + "\n"


def build_files(case, result, cfg, code_rev, snapshot_hash):
    cases = result["cash"]["cases"]
    files = {
        "summary.json": {k: v for k, v in result.items() if k not in ("cash", "growth", "exceptions", "milestones")},
        "forecast.json": {"cash": result["cash"], "growth": result["growth"], "thresholds": result["thresholds"], "reinvestment": result["reinvestment"]},
        "to_acquisition.json": {"businesses": result["milestones"], "note": "Confirmed businesses only. Unmatched payments are left out."},
        "exceptions.csv": table(["key", "issue", "value_minor", "evidence", "candidates", "proposed_check"],
                                [[x["key"], x["issue"], x["value_minor"], x["evidence"], "|".join(x["candidates"]), x["proposed_check"]] for x in result["exceptions"]]),
        "clients.csv": table(["month", "account", "confirmed", "service_minor", "setup_minor", "job_fees_minor", "refunds_minor", "fees_minor", "delivery_minor", "direct_known_minor",
                              "shared_share_minor", "after_shared_minor", "margin_claim"],
                             [[m, *(a[k] for k in ("account", "confirmed", "service_minor", "setup_minor", "job_fees_minor", "refunds_minor", "fees_minor", "delivery_minor", "direct_known_minor",
                                                   "shared_share_minor", "after_shared_minor", "margin_claim"))] for m, x in result["clients"].items() for a in x["accounts"]]),
        "cash_13_weeks.csv": table(["case", "week", "from", "opening", "in", "out", "closing", "lowest", "headroom", "net_so_far"],
                                   [[n, *(r[k] for k in ("week", "from", "opening", "in", "out", "closing", "lowest", "headroom", "net_so_far"))] for n, c in cases.items() for r in c["rows"]]),
        "brief.md": brief_md(case, result), "doodle_preview.txt": digest(result) + "\n"}
    texts = {n: v if isinstance(v, str) else json.dumps(v, sort_keys=True, ensure_ascii=False) for n, v in files.items()}
    found = {n: k for n, t in texts.items() if (k := personal_data(t))}
    if found:
        raise EngineError("refused to save: private data found in " + ", ".join(f"{n} ({'/'.join(k)})" for n, k in found.items()))
    key = {"snapshot": snapshot_hash, "cfg": cfg, "known": result["known_before"], "occurred": result["occurred_before"], "code": code_rev, "v": ENGINE_VERSION}
    manifest = {"schema_version": SCHEMA_VERSION, "engine_version": ENGINE_VERSION, "definitions_version": DEFINITIONS_VERSION, "status": result["status"], "mode": result["mode"],
                "run_id": f"{result['known_before'][:10].replace('-', '')}_{result['mode']}_{sha256_of(key)[:12]}", "known_before": result["known_before"],
                "occurred_before": result["occurred_before"], "sections": result["sections"], "synthetic": bool(case.get("synthetic")), "input_hashes": {"snapshot": snapshot_hash},
                "sources": case.get("sources"), "config": cfg, "code_revision": code_rev, "file_hashes": {n: sha256_of(t) for n, t in sorted(texts.items())},
                "content_hash": sha256_of(texts), "costs": {"network_requests": 0, "model_calls": 0, "spend_minor": 0}}
    return files, manifest
