"""Outputs: private JSON, Nik's brief, a client preview, care items and immutable run storage.

Nothing here sends. The client preview is a draft for the existing monthly report and
fortnightly update; private rankings, uncertain matches and rival detail stay in the brief.
"""
import json
import os
import shutil
from html import escape

from . import ENGINE_VERSION, SCHEMA_VERSION
from .util import EngineError, atomic_write_json, sha256_of, short_id, write_text_atomic

MEANINGFUL_PP = 5.0


def _fmt_date(d):
    from datetime import date
    x = date.fromisoformat(d[:10])
    return f"{x.day} {x.strftime('%B %Y')}"


def client_preview(result, cfg, enquiries=None, delivery_evidence=None):
    """Spec section 14. Returns {"featured", "anchor", "text", "fortnightly_line", "map_alt"}."""
    if result.get("status") == "held":
        return {"blocked": "identity held", "text": None}
    port = result.get("portfolio") or {}
    anchor = port.get("anchor")
    services = {s["service_id"]: s for s in (result.get("catalogue") or {}).get("services") or []}
    reg = {r["term_key"]: r for r in (result.get("terms") or {}).get("register") or []}
    allow_legacy = cfg.get("legacy_client_display")
    rows = [m for m in result.get("measurements") or [] if (allow_legacy or not m["legacy"])
            and m["term_key"] in reg and not reg[m["term_key"]]["branded"] and not reg[m["term_key"]]["excluded"]]
    compared = [m for m in rows if m.get("comparison") and m["comparison"]["reliable"]]
    improved = [m for m in compared if (m["comparison"]["change_pp"] or 0) >= MEANINGFUL_PP]

    def main(m):
        return 1 if services.get(reg[m["term_key"]]["service_id"], {}).get("priority") == "main" else 0

    featured, mode = None, None
    if improved:
        featured = sorted(improved, key=lambda m: (-main(m), -m["comparison"]["current"]["hits"], reg[m["term_key"]]["term_id"]))[0]
        mode = "improved"
    else:
        standing = [m for m in rows if m["coverage_ok"]]
        if standing:
            featured = sorted(standing, key=lambda m: (-main(m), -(m["current"]["exposure"] or 0), reg[m["term_key"]]["term_id"]))[0]
            mode = "standing" if featured.get("comparison") and featured["comparison"]["reliable"] else "starting"
    lines = []
    if featured is None:
        legacy_only = bool(result.get("measurements")) and not allow_legacy and all(
            m["legacy"] for m in result["measurements"])
        mode = "no_map_legacy" if legacy_only else "no_map"
        if legacy_only:
            lines.append("We have not shown a map this month while we move your area checks to a more exact method. "
                         "The first map from the new checks will follow.")
        else:
            lines.append("We have not shown a map this month because the latest checks did not cover enough of your area "
                         "to give a fair picture. We will repeat the check before the next report.")
        if delivery_evidence:
            lines.append(delivery_evidence)
    else:
        q = featured["query"]
        if mode == "improved":
            c = featured["comparison"]
            lines.append(f"Your business appeared in the first three local results for {q} at {c['current']['hits']} of "
                         f"{c['common_valid']} comparable points, up from {c['baseline']['hits']}.")
        elif mode == "standing":
            c = featured["comparison"]
            if not c["current"]["hits"] and not c["baseline"]["hits"]:
                lines.append(f"Your business is not yet in the first three local results for {q} at any of the "
                             f"{c['common_valid']} points we compared. This is the starting point we are working from.")
            else:
                lines.append(f"Your business currently appears in the first three local results for {q} at "
                         f"{c['current']['hits']} of {c['common_valid']} comparable points "
                         f"({'the same as' if c['change_pp'] == 0 else 'down from' if c['change_pp'] < 0 else 'up from'} "
                         f"{c['baseline']['hits']} last time).")
        else:
            cur = featured["current"]
            if not cur["hits"]:
                lines.append(f"Starting measurement: your business is not yet in the first three local results for {q} "
                             f"at any of the {cur['valid']} points we checked.")
            else:
                lines.append(f"Starting measurement: your business appeared in the first three local results for {q} at "
                         f"{cur['hits']} of {cur['valid']} points we checked.")
        if anchor and anchor["term_key"] != featured["term_key"]:
            am = next((m for m in rows if m["term_key"] == anchor["term_key"] and m.get("comparison")
                       and m["comparison"]["reliable"]), None)
            if am:
                c = am["comparison"]
                verb = "rose" if c["change_pp"] > 0 else "fell" if c["change_pp"] < 0 else "held"
                lines.append(f"The broader {anchor['text']} search {verb} from {c['baseline']['hits']} to "
                             f"{c['current']['hits']}." if verb != "held" else
                             f"The broader {anchor['text']} search held at {c['current']['hits']}.")
            else:
                lines.append(f"We are still building a fair comparison for {anchor['text']}.")
    nxt = (result.get("decisions") or {}).get("primary") or {}
    if nxt.get("kind") == "outer_districts":
        lines.append("We will look at the outer districts next.")
    elif nxt.get("kind") == "review_gap":
        lines.append("One useful step: keep asking every customer for an honest review after each job.")
    if enquiries and enquiries.get("genuine") is not None:
        lines.append(f"We recorded {enquiries['genuine']} genuine enquir{'y' if enquiries['genuine'] == 1 else 'ies'} "
                     "across the business this period.")
    text = " ".join(lines)
    if "\u2014" in text or "\u2013" in text:
        raise EngineError("client copy must not contain dashes of that kind")
    alt = caption = None
    if featured is not None:
        cells = featured["cells"]
        hits = sum(c["state"] == "top3" for c in cells)
        shown = hits + sum(c["state"] == "not_top3" for c in cells)
        unknown = sum(c["state"] == "unknown" for c in cells)
        fp = featured["footprint"]
        areas = sorted({c["area"] for c in cells if c["state"] == "top3" and c["area"]})
        caption = (f"{featured['query']}, checked {featured['current_at'][:10]}, {fp['size']} by {fp['size']} square grid "
                   f"reaching {fp['half_width_km']:g} km each way from {fp['centre']}")
        alt = (f"Map for {caption}. {hits} of {shown} points show the business in the first three local results."
               + (f" {unknown} points had no fair reading and are grey." if unknown else "")
               + (f" Areas in the first three include {', '.join(areas[:4])}." if areas else ""))
    return {"mode": mode, "featured_term": featured["query"] if featured else None,
            "selection_reason": {"improved": "commercially important term with a meaningful improvement",
                                 "standing": "no term improved; strongest relevant current coverage",
                                 "starting": "no comparable earlier run; starting measurement",
                                 "no_map": "no grid met the coverage rule",
                             "no_map_legacy": "only legacy combined scans; client display of legacy data is off"}[mode],
            "dates": featured["comparison"] and [featured["comparison"]["baseline_at"], featured["comparison"]["current_at"]]
            if featured else None,
            "text": text, "map_alt": alt, "map_caption": caption, "fortnightly_line": lines[0] if lines else None}


MAP_STYLE = {"top3": ("#1f7a3d", "In the first three"), "not_top3": ("#c9502e", "Checked, not in the first three"),
             "unknown": ("#b0b8c2", "No fair reading"), "outside": ("#ffffff", "Outside the area")}


def map_svg(result, preview):
    """Labelled client map as a plain SVG. Row and column only: no coordinates, no map tiles, no network."""
    q = preview.get("featured_term")
    m = next((x for x in result.get("measurements") or [] if x["query"] == q and not x["legacy"]), None) if q else None
    if not m:
        return None
    size, step, top = m["footprint"]["size"], 60, 70
    width, height = max(size * step + 40, 460), size * step + top + 120
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
           f'aria-labelledby="t d" font-family="sans-serif">', f'<title id="t">{escape(q)}</title>',
           f'<desc id="d">{escape(preview["map_alt"])}</desc>', f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
           f'<text x="20" y="30" font-size="18" font-weight="bold">{escape(q)}</text>',
           f'<text x="20" y="50" font-size="12" fill="#444">Checked {m["current_at"][:10]}, around '
           f'{escape(m["footprint"]["centre"])}, north at the top</text>']
    for c in m["cells"]:
        colour, label = MAP_STYLE[c["state"]]
        x, y = 20 + c["col"] * step + step // 2, top + c["row"] * step + step // 2
        mark = {"top3": "\u2713", "not_top3": "", "unknown": "?", "outside": ""}[c["state"]]
        out.append(f'<g><title>{escape((c["area"] or "") + ": " + label)}</title>'
                   f'<circle cx="{x}" cy="{y}" r="22" fill="{colour}" stroke="#d5d9de"/>'
                   f'<text x="{x}" y="{y + 6}" font-size="18" fill="#ffffff" text-anchor="middle">{mark}</text></g>')
    for i, state in enumerate(("top3", "not_top3", "unknown")):
        y = top + size * step + 28 + i * 24
        out.append(f'<circle cx="32" cy="{y - 4}" r="8" fill="{MAP_STYLE[state][0]}"/>'
                   f'<text x="48" y="{y}" font-size="13">{MAP_STYLE[state][1]}</text>')
    return "\n".join([*out, "</svg>"]) + "\n"


def brief_markdown(result, preview):
    """Nik's private brief. Short, British English, no client contact details."""
    out = [f"# Local search brief: {result['tenant']} ({result['as_of_date']})", "",
           f"Status: **{result['status']}**"]
    if result["status"] == "held":
        out += ["", "Identity held. Nothing below may be used.", *[f"- {c}" for c in result["identity"]["conflicts"]]]
        return "\n".join(out) + "\n"
    p = result["portfolio"]
    a = p.get("anchor")
    out += ["", "## Search plan", f"- Anchor: {a['text'] if a else 'none'} "
            + (f"(score {a['score']}, {a['band']}, known weight {a['known_weight']}/100)" if a else ""),
            *[f"- Opportunity: {o['text']} (score {o['score']}, {o['band']})" for o in p["opportunities"]],
            f"- Review on {p['review_on']}. Portfolio {p['status']}.",
            f"- Plain trade-term baseline: {p['trade_term_baseline']['text'] if p.get('trade_term_baseline') else 'none'}"
            + (" (scoring picked a different anchor)" if p.get("differs_from_baseline") else " (same as the scoring)"),
            *[f"- {x}" for x in p["log"]]]
    out += ["", "## Measurement"]
    for m in result["measurements"]:
        cur = m["current"]
        line = f"- {m['query']}{' (legacy combined)' if m['legacy'] else ''}: {cur['hits']}/{cur['valid']} valid of {cur['expected']}"
        if cur.get("presence") is not None:
            line += f", pack shown at {cur['presence']:.0%}"
        c = m.get("comparison")
        if c:
            line += (f"; vs {c['baseline_at'][:10]}: {c['baseline']['hits']}/{c['common_valid']} to {c['current']['hits']}/"
                     f"{c['common_valid']} ({c['change_pp']:+} pp)" if c["reliable"] else
                     f"; trend withheld: {'; '.join(c['withheld_reasons'])}")
        out.append(line)
        if m["rivals"]:
            r = m["rivals"][0]
            out.append(f"  - most seen rival: {r['name']} (top three at {r['top3_points']} points, {r['reviews']} reviews). "
                       f"Sample: {m['rival_sample']}.")
    ms = result.get("milestone") or {}
    out += ["", "## Reviews", f"- {ms.get('text') or ms.get('reason')}"]
    if ms.get("caveat"):
        out.append(f"- Caveat: {ms['caveat']}")
    d = result["decisions"]
    out += ["", "## Next action"]
    if d.get("primary"):
        pr = d["primary"]
        out += [f"- **{pr['action']}** (owner {pr['owner']}, review {pr['due_at']})", f"  - Why: {pr['mechanism']}",
                f"  - Success test: {pr['success_test']}"]
    out += [f"- Alternative: {x['action']}" for x in d.get("alternatives") or []]
    out += [f"- Held: {h['issue_id']} ({h['reason']})" for h in d.get("held") or []]
    out += ["", "## Plan and cost", f"- Estimate ${result['plan']['estimate_usd']:.2f} (USD, unverified planning rates). "
            f"Status {result['plan']['status']}.", *[f"- Blocked: {b}" for b in result["plan"]["blocked_by"]]]
    if result["catalogue"]["contradictions"]:
        out += ["", "## Catalogue contradictions", *[f"- {c}" for c in result["catalogue"]["contradictions"]]]
    if result["gaps"]:
        out += ["", "## Gaps", *[f"- {g}" for g in result["gaps"]]]
    if result.get("input_notes"):
        out += ["", "## Notes from the saved files", *[f"- {n}" for n in result["input_notes"]]]
    if preview and preview.get("text"):
        out += ["", "## Client preview (draft, not sent)", "", preview["text"]]
    return "\n".join(out) + "\n"


def care_items(results):
    """Input for `wake.py care`: one stable ref per changed decision. No times or prose variation."""
    items = []
    for r in results:
        if r.get("status") == "held":
            items.append({"ref": f"{r['tenant']}/identity", "priority": "data_gap",
                          "fingerprint": sha256_of(sorted(r["identity"]["conflicts"]))[:16]})
            continue
        pr = (r.get("decisions") or {}).get("primary")
        if not pr or pr.get("kind") == "observe":
            continue
        prio = "urgent" if pr["kind"] == "delivery_broken" else "data_gap" if pr["kind"] == "measurement_gap" else "investigate"
        items.append({"ref": pr["issue_id"], "priority": prio,
                      "fingerprint": sha256_of([pr["kind"], pr["service_id"], sorted(pr["evidence_refs"]), prio])[:16]})
    return {"items": items}


def changed_digest(result, previous_result):
    """Issues that are new or changed since the last successful run."""
    def keyed(r):
        d = (r or {}).get("decisions") or {}
        return {x["issue_id"]: sha256_of([x["kind"], x["evidence_refs"], x["action"]])
                for x in [d.get("primary"), *(d.get("alternatives") or [])] if x}
    now, before = keyed(result), keyed(previous_result)
    return {"new": sorted(set(now) - set(before)), "changed": sorted(k for k in now if k in before and now[k] != before[k]),
            "resolved": sorted(set(before) - set(now))}


class RunStore:
    """data/local_seo/<tenant>/runs/<run_id>/ written once. latest_success.json points at the last complete run."""

    def __init__(self, root):
        self.root = root

    def _tenant_dir(self, tenant):
        if not tenant or "/" in tenant or "\\" in tenant or tenant.startswith("."):
            raise EngineError("unsafe tenant id")
        return os.path.join(self.root, tenant)

    def latest(self, tenant, before=None):
        """Last successful run. With `before` (an ISO instant), the last successful run strictly earlier,
        so a rerun of the same inputs never reads its own earlier output as history."""
        if before is None:
            p = os.path.join(self._tenant_dir(tenant), "latest_success.json")
            if not os.path.exists(p):
                return None
            with open(p, encoding="utf-8") as f:
                idx = json.load(f)
            run_id = idx["run_id"]
        else:
            runs = os.path.join(self._tenant_dir(tenant), "runs")
            best = None
            for name in (sorted(os.listdir(runs)) if os.path.isdir(runs) else []):
                mp = os.path.join(runs, name, "manifest.json")
                if name.endswith(".partial-tmp") or not os.path.exists(mp):
                    continue
                with open(mp, encoding="utf-8") as f:
                    m = json.load(f)
                if m.get("history_ok") and m["as_of"] < before and (best is None or m["as_of"] > best[0]):
                    best = (m["as_of"], name)
            if not best:
                return None
            run_id = best[1]
        with open(os.path.join(self._tenant_dir(tenant), "runs", run_id, "result.json"), encoding="utf-8") as f:
            return json.load(f)

    def save(self, result, manifest, preview, brief, map_svg=None):
        tenant = result["tenant"]
        run_id = manifest["run_id"]
        final = os.path.join(self._tenant_dir(tenant), "runs", run_id)
        if os.path.exists(final):
            with open(os.path.join(final, "manifest.json"), encoding="utf-8") as f:
                old = json.load(f)
            if old.get("result_hash") == manifest["result_hash"]:
                return {"run_dir": final, "written": False, "reason": "identical run already stored"}
            raise EngineError(f"run {run_id} already exists with different content; refusing to overwrite")
        tmp = final + ".partial-tmp"
        if os.path.exists(tmp):
            shutil.rmtree(tmp)
        atomic_write_json(os.path.join(tmp, "result.json"), result)
        atomic_write_json(os.path.join(tmp, "client_preview.json"), preview)
        write_text_atomic(os.path.join(tmp, "brief.md"), brief)
        if map_svg:
            write_text_atomic(os.path.join(tmp, "client_map.svg"), map_svg)
        atomic_write_json(os.path.join(tmp, "manifest.json"), manifest)
        os.replace(tmp, final)
        index = os.path.join(self._tenant_dir(tenant), "latest_success.json")
        newest = None
        if os.path.exists(index):
            with open(index, encoding="utf-8") as f:
                newest = json.load(f).get("as_of")
        if manifest.get("history_ok") and (newest is None or result["as_of"] >= newest):
            atomic_write_json(os.path.join(self._tenant_dir(tenant), "latest_success.json"),
                              {"run_id": run_id, "as_of": result["as_of"], "status": result["status"]})
        return {"run_dir": final, "written": True}


def history_ok(result):
    """May the next run compare itself with this one? Yes with known gaps, no when held, when a source
    failed, or when a source the previous run had has gone missing."""
    return result["status"] in ("complete", "partial") and not result.get("degraded")


def manifest(result, case, cfg_hash, code_rev, as_of, previous=None):
    result_hash = sha256_of(result)
    previous_hash = sha256_of(previous) if previous else None
    inputs = {name: sha256_of(block) for name, block in sorted((case.get("sources") or {}).items())}
    inputs["registry"] = sha256_of(case.get("registry") or {})
    run_id = f"{as_of[:10].replace('-', '')}_{short_id('r', {'inputs': inputs, 'cfg': cfg_hash, 'as_of': as_of, 'engine': ENGINE_VERSION, 'code': code_rev, 'previous': previous_hash}, 10)[2:]}"
    return {"schema_version": SCHEMA_VERSION, "run_id": run_id, "tenant": result["tenant"], "as_of": as_of,
            "input_hashes": inputs, "config_hash": cfg_hash, "code_revision": code_rev, "result_hash": result_hash,
            "engine_version": ENGINE_VERSION, "previous_result_hash": previous_hash, "history_ok": history_ok(result),
            "status": result["status"], "network_requests": 0, "spend_usd": 0}
