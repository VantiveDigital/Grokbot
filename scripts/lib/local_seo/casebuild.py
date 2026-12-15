"""Build one client's case from files the toolkit has already saved. Reads disk only.

  clients.json                        registry entry (the authority on ids)
  data/evidence/<any slug>/           Groundwork scans and onboarding, reviews, missed calls (collect_evidence.py)
  data/map_grid/<slug>/               paid scans run from the toolkit
  data/gbp_services/<slug>/           services and access on the Google profile
  data/gsc_performance/<slug>/        Search Console queries
  data/keyword_volumes/<slug|town>/   monthly searches
  data/labels/<evidence slug>.json    reviewed enquiries
  data/local_seo_notes/<slug>.json    Nik's decisions, optional (format in docs/local_seo/README.md)

Each block carries the ids found in its own file, so the engine's identity checks still decide. Evidence
is joined on the Google profile id because a client's slug can differ between the registry and Groundwork.
Anything left out is said in build.notes.
"""
import hashlib
import json
import os
import re
from datetime import timedelta

from . import terms
from .adapters import CASE_SCHEMA
from .util import EngineError, atomic_write_json, iso, norm_domain, norm_text, parse_instant, short_id

BUILDER = "casebuild/1"
NOTE_VALUES = {"priority": ("main", "offered", "declined"), "capacity": ("confirmed", "unknown", "none"),
               "value": ("high", "medium", "low", "unknown")}
FORM_STATUS = {"main": "main", "do": "offered", "dont": "declined"}
FAULT_DAYS = 14      # an older silent missed call may already be fixed
ENQUIRY_DAYS = 28


class Saved:
    """Dated files written by the toolkit, newest first by the time inside the file, never after as_of."""

    def __init__(self, data_dir, as_of, notes):
        self.data, self.as_of, self.notes, self.inputs = data_dir, as_of, notes, {}

    def rows(self, script, slug):
        folder = os.path.join(self.data, script, slug)
        out = []
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if not name.endswith(".json"):
                continue
            ref = f"{script}/{slug}/{name}"
            try:
                with open(os.path.join(folder, name), "rb") as f:
                    raw = f.read()
                body = json.loads(raw.decode("utf-8"))
                at = parse_instant((body.get("_meta") or {}).get("generated_at"))
                if at is None:
                    raise EngineError("no saved time")
            except Exception as exc:
                self.notes.append(f"{ref}: not read ({type(exc).__name__})")
                continue
            if at <= self.as_of:
                out.append({"ref": ref, "at": at, "body": body, "sha256": hashlib.sha256(raw).hexdigest()})
        return sorted(out, key=lambda r: (r["at"], r["ref"]), reverse=True)

    def slugs(self, script):
        folder = os.path.join(self.data, script)
        if not os.path.isdir(folder):
            return []
        return sorted(d for d in os.listdir(folder) if os.path.isdir(os.path.join(folder, d)))

    def used(self, row):
        self.inputs[row["ref"]] = {"file": row["ref"], "sha256": row["sha256"], "saved_at": iso(row["at"])}
        return row["body"]

    def optional(self, kind, slug):
        path = os.path.join(self.data, kind, f"{slug}.json")
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            raw = f.read()
        ref = f"{kind}/{slug}.json"
        self.inputs[ref] = {"file": ref, "sha256": hashlib.sha256(raw).hexdigest(), "saved_at": None}
        return json.loads(raw.decode("utf-8-sig"))


def _other_form(name):
    """Singular or plural of the last word. Used to recognise a search, never to propose one."""
    n = norm_text(name)
    return n[:-1] if n.endswith("s") and not n.endswith("ss") else n + "s"


def _service(name, priority, ref):
    return {"service_id": norm_text(name).replace(" ", "_"), "name": name.strip(), "priority": priority,
            "aliases": [norm_text(name)], "match_only": [_other_form(name)], "capacity": "unknown", "value": "unknown", "evidence_ref": ref}


def _read_notes(saved, client):
    notes = saved.optional("local_seo_notes", client["slug"]) or {}
    if notes:
        mine = client.get("gbp_location_id")
        if not mine or notes.get("gbp_location_id") != mine:
            raise EngineError("notes file does not carry this client's gbp_location_id")
        for s in notes.get("services") or []:
            if not norm_text(s.get("name")):
                raise EngineError("notes file: a service has no name")
            for field, allowed in NOTE_VALUES.items():
                if s.get(field) not in (None, *allowed):
                    raise EngineError(f"notes file: {field} must be one of {', '.join(allowed)}")
    return notes


def _registry(client, notes, say):
    reg = {"tenant": client["slug"], "display_name": client["name"], "trade": client.get("trade"),
           "main_town": notes.get("main_town") or client.get("town"), "nation": notes.get("nation"),
           "gbp_location_id": client.get("gbp_location_id") or None, "place_id": client.get("google_place_id") or None,
           "cid": notes.get("cid"), "ghl_location_id": client.get("ghl_location_id") or None,
           "phone": client.get("gbp_phone"), "domain": norm_domain(client.get("website")),
           "groundwork_client_id": notes.get("groundwork_client_id"),
           "groundwork_location_id": notes.get("groundwork_location_id"),
           "location_ref": client.get("gbp_location_id") or client.get("google_place_id") or None}
    if not reg["nation"]:
        say("nation not recorded, so a town-level volume request cannot be planned (add it to the notes file)")
    if client.get("gbp_alt_location_ids"):
        say("a second Google profile is on file for this client; confirm which one is real")
    return reg


def _brands(client, notes, services, town, say):
    if notes.get("brand_names"):
        return notes["brand_names"]
    ordinary = set(norm_text(f"{client.get('trade') or ''} {town or ''}").split()) | terms.FILLER
    for s in services:
        ordinary |= {w for a in s["aliases"] for w in a.split()}
    if all(w in ordinary for w in norm_text(client["name"]).split()):
        # "Local Plumber" as a brand would hide real customer searches.
        say("business name is made of ordinary trade words, so it is not treated as a brand; add brand_names to the notes")
        return []
    return [client["name"]]


def _evidence(saved, client, say):
    """Newest evidence file for this Google profile, whatever folder it sits in."""
    mine, found, same_slug = client.get("gbp_location_id"), [], []
    for slug in saved.slugs("evidence"):
        for row in saved.rows("evidence", slug):
            theirs = (row["body"].get("identity") or {}).get("gbp_location_id")
            if mine and theirs == mine:
                found.append(row)
            elif slug == client["slug"]:
                same_slug.append((row, theirs))
    if found:
        return max(found, key=lambda r: (r["at"], r["ref"]))
    if same_slug:
        row, theirs = max(same_slug, key=lambda x: x[0]["at"])
        if theirs:
            return row  # carries a different profile id: the engine holds the account
        say(f"{row['ref']}: no Google profile id inside, so it was not used")
    return None


def _evidence_blocks(row, saved, client, say):
    from .. import success  # its imports need the toolkit's requirements
    ev = saved.used(row)
    who = ev["identity"]
    clash = success.identity_conflicts(who, ev)
    if clash:
        raise EngineError("evidence file mixes clients: " + "; ".join(clash))
    ids = {"gbp_location_id": who.get("gbp_location_id"), "groundwork_client_id": who.get("client_id"),
           "ghl_location_id": who.get("ghl_location_id")}
    out, runs, grids = {}, [], []

    def block(source):
        b = ev.get(source) or {"error": "not collected"}
        return b, {"collected_at": iso(parse_instant(b.get("collected_at")) or row["at"]), "ids": ids}

    gw, base = block("groundwork")
    if gw.get("error"):
        out["onboarding"] = {**base, "error": True}
        say("Groundwork could not be read when the evidence was collected")
    else:
        if gw.get("onboarding"):
            out["onboarding"] = {**base, **gw["onboarding"]}
        runs, grids = _groundwork_runs(gw, client, say)

    g, base = block("google")
    total = (g.get("reviews") or {}).get("total")
    if g.get("error"):
        out["reviews"] = {**base, "error": True}
    elif isinstance(total, int):
        out["reviews"] = {**base, "total": total}

    h, base = block("ghl")
    if h.get("error"):
        out["delivery"] = {**base, "error": True}
    elif h.get("limits_hit"):
        say("business line read hit its limit, so missed calls and enquiries are unknown")
    else:
        out.update(_phone_blocks(h, base, saved, who.get("slug"), row["ref"], say))
    broken = (ev.get("site") or {}).get("broken")
    if broken and "faults" in out.get("delivery", {}):
        out["delivery"]["faults"].append({"summary": f"enquiry route broken: {broken}", "ref": row["ref"]})
    return out, runs, grids, ids


def _phone_blocks(h, base, saved, slug, ref, say):
    from .. import success
    end = parse_instant(base["collected_at"])
    events = h.get("events") or []
    silent = [m for m in success.call_handling(events, end)["silent"]
              if parse_instant(m["at"]) >= end - timedelta(days=FAULT_DAYS)]
    faults = [{"summary": f"{success.plural(len(silent), 'missed call')} in the last {FAULT_DAYS} days got no text back",
               "ref": ref}] if silent else []
    out = {"delivery": {**base, "faults": faults, "profile_verified": None}}
    start = end - timedelta(days=ENQUIRY_DAYS)
    ledger = success.classify(events, saved.optional("labels", slug) or {})["ledger"]
    recent = [r for r in ledger if parse_instant(r["at"]) >= start]
    unsure = sum(r["category"] == "uncertain" for r in recent)
    if unsure:
        say(f"{success.plural(unsure, 'enquiry', 'enquiries')} in the last {ENQUIRY_DAYS} days not reviewed, "
            "so genuine enquiries are unknown")
    else:
        out["enquiry_trends"] = {**base, "this_period": {
            "genuine": sum(r["category"] == "genuine" for r in recent),
            "window": [start.date().isoformat(), end.date().isoformat()]}}
    return out


def _groundwork_runs(gw, client, say):
    """Scans with point positions. Older evidence files lack them and cannot be placed on a grid."""
    runs, grids, bare, bad = [], {}, 0, 0
    for s in gw.get("scans") or []:
        stored = (gw.get("grids") or {}).get(str(s.get("grid_generation")))
        if not stored or not s.get("scan") or not s.get("completed_at"):
            bare += 1
            continue
        try:
            grid = _stored_grid(stored, s["grid_generation"], client)
            ids = sorted(f"r{p['row']}c{p['col']}" for p in stored)
            made = []
            for term, points in sorted(s["terms"].items()):
                pts = [{"point_id": f"r{p['row']}c{p['col']}", "position": p.get("position"),
                        "no_results": bool(p.get("no_results")), "competitors": p.get("competitors") or []} for p in points]
                if sorted(p["point_id"] for p in pts) != ids:
                    raise EngineError("points do not match the grid")
                made.append(_run(f"gw-{s['scan'][:8]}-{norm_text(term).replace(' ', '-')}", term, grid["grid_key"],
                                 s["completed_at"], s.get("failed_points"), pts))
        except (EngineError, KeyError, TypeError, ValueError):
            bad += 1
            continue
        grids[grid["grid_key"]] = grid
        runs += made
    if bare:
        say(f"{bare} Groundwork scan(s) saved without point positions; run collect_evidence.py again to include them")
    if bad:
        say(f"{bad} Groundwork scan(s) left out: points do not match their grid")
    return runs, list(grids.values())


def _run(run_id, query, grid_key, completed_at, failed, points, flags=()):
    return {"run_id": run_id, "method": "legacy", "query": query, "grid_key": grid_key, "device": "mobile", "depth": 20,
            "completed_at": iso(parse_instant(completed_at)), "failed_points": failed, "flags": list(flags), "points": points}


def _stored_grid(points, generation, client):
    size = max(int(p["row"]) for p in points) + 1
    lats = [float(p["lat"]) for p in points]
    half = round((max(lats) - min(lats)) * 110.574 / 2, 2)
    return {"grid_key": f"groundwork-{generation}-{size}x{size}-{half:g}km", "size": size, "half_width_km": half,
            "centre_ref": f"the {client.get('town') or 'stored'} centre point", "centre_rationale": "Groundwork's stored grid",
            "stored_points": points}


def _map_grid_runs(saved, client, say):
    runs, grids, left = [], {}, 0
    for row in saved.rows("map_grid", client["slug"]):
        b = row["body"]
        target = b.get("target") or {}
        if not target.get("place_id") or target["place_id"] != client.get("google_place_id"):
            left += 1
            continue
        g = b["grid"]
        ids = [f"r{c['row']}c{c['col']}" for c in b["cells"]]
        if len(ids) != g["size"] ** 2 or len(set(ids)) != len(ids):
            say(f"{row['ref']}: {len(ids)} points for a {g['size']} by {g['size']} grid, left out")
            continue
        saved.used(row)
        # Hashed because the key appears in results and the plain one would hold coordinates.
        key = f"toolkit-{g['size']}x{g['size']}-{g['radius_km']:g}km-{short_id('c', [g['lat'], g['lng']], 6)}"
        grids[key] = {"grid_key": key, "size": g["size"], "half_width_km": g["radius_km"],
                      "labels": {i: c.get("town") for i, c in zip(ids, b["cells"])},
                      "centre": {"ref": f"the {client.get('town') or 'scan'} centre point", "lat": g["lat"], "lng": g["lng"],
                                 "rationale": "centre used by map_grid.py"}}
        pts = [{"point_id": i, "position": c.get("position"), "no_results": bool(c.get("no_results")),
                "error": c.get("source") == "error", "competitors": c.get("competitors") or []}
               for i, c in zip(ids, b["cells"])]
        flags = [] if target.get("name") == client["name"] else [f"matched under the name '{target.get('name')}'"]
        stem = os.path.splitext(os.path.basename(row["ref"]))[0]
        runs.append(_run(f"mg-{stem}", b["keyword"], key, b["completed_at"], 0, pts, flags))
    if left:
        say(f"{left} map_grid file(s) left out: place id missing or not this client's")
    return runs, list(grids.values())


def _catalogue(client, notes, onboarding, profile_row, saved, ids, places, say):
    """Form first. The Google profile's list only stands in when there is no usable form."""
    form = onboarding if onboarding and not onboarding.get("error") else {}
    items = form.get("services") or []
    services = [_service(i["name"], FORM_STATUS[i["status"]], "onboarding form")
                for i in items if i.get("status") in FORM_STATUS]
    if len(items) > len(services):
        say(f"{len(items) - len(services)} service(s) on the form were never answered, so they are not assumed either way")
    if form.get("avoid"):
        say("the form has a note on work to avoid; read it and add any declined services to the notes file")
    from_form, block_ids, at = bool(services), ids, form.get("collected_at")
    profile = profile_row["body"] if profile_row else {}
    if services:
        declined = {a for s in services if s["priority"] == "declined" for a in s["aliases"] + s["match_only"]}
        for name in profile.get("services") or []:
            if norm_text(name) in declined:
                say(f"'{name}' is on the Google profile but the form says they do not do it")
    elif profile.get("services"):
        services = [_service(n, "offered", "Google profile, not confirmed by the owner") for n in profile["services"]]
        block_ids, at = {"place_id": profile.get("place_id")}, iso(profile_row["at"])
    elif notes.get("services"):
        block_ids = {"gbp_location_id": notes["gbp_location_id"]}
    by_name = {norm_text(s["name"]): s for s in services}
    for n in notes.get("services") or []:
        key = norm_text(n["name"])
        s = by_name.setdefault(key, _service(n["name"], n.get("priority") or "offered", "Nik's notes"))
        s.update({k: n[k] for k in ("priority", "capacity", "value", "requires_confirmation") if n.get(k) is not None})
        s["aliases"] = list(dict.fromkeys([norm_text(a) for a in n.get("aliases") or []] + s["aliases"]))
    if not by_name:
        say("no confirmed services on the form, the profile or in the notes")
        return None, from_form
    zones = {}
    towns = form.get("towns") or [re.sub(r"( [A-Z]{1,2}\d\w*)?,.*$", "", p) for p in profile.get("service_area") or [] if p]
    for name in [notes.get("main_town") or client.get("town"), *towns]:
        if name:
            zones[norm_text(name)] = {"name": name, "served": True, "source": "registry, form or profile"}
    for z in notes.get("zones") or []:
        zones[norm_text(z["name"])] = {"name": z["name"], "served": bool(z["served"]), "source": "Nik's notes"}
    known = sorted({p for p in places if p and p != "Open countryside" and norm_text(p) not in zones})
    return {"collected_at": at or iso(saved.as_of), "ids": block_ids, "services": list(by_name.values()),
            "zones": list(zones.values()), "known_places": known, "overrides": notes.get("overrides") or {}}, from_form


def _search_console(saved, client, say):
    rows = saved.rows("gsc_performance", client["slug"])
    if not rows:
        return None
    b = saved.used(rows[0])
    queries = [{"query": q["query"], "impressions": q.get("impressions"), "clicks": q.get("clicks")}
               for q in b.get("top_queries") or []]
    say(f"Search Console file holds only the top {len(queries)} searches; gsc_performance.py --top 250 saves more")
    return {"collected_at": iso(rows[0]["at"]), "ids": {"domain": b["site"].removeprefix("sc-domain:")},
            "window": [b["from"], b["to"]], "queries": queries}


def _volumes(saved, client, town, cfg, say):
    if not town:
        return None
    folders = dict.fromkeys([client["slug"], re.sub(r"\W+", "-", town.lower())])
    files = sorted((r for f in folders for r in saved.rows("keyword_volumes", f)
                    if norm_text(r["body"].get("town")) == norm_text(town)), key=lambda r: (r["at"], r["ref"]), reverse=True)
    limit = timedelta(hours=cfg["freshness_hours"]["volumes"])
    files = files[:1] + [r for r in files[1:] if saved.as_of - r["at"] <= limit]
    seen = {}
    for r in files:
        b = saved.used(r)
        for v in b.get("volumes") or []:
            # keyword_volumes.py writes 0 both for "no searches" and for "Google gave no figure".
            seen.setdefault(norm_text(v["keyword"]), {
                "keyword": v["keyword"], "volume": v["search_volume"], "scope_actual": b.get("scope"),
                "scope_requested": f"{town},England,United Kingdom"} if v.get("search_volume") else None)
    rows = [v for v in seen.values() if v]
    if len(rows) < len(seen):
        say(f"{len(seen) - len(rows)} search(es) came back with no volume figure; treated as unknown, not zero")
    return {"collected_at": iso(min(r["at"] for r in files)), "ids": {"main_town": town}, "rows": rows} if rows else None


def build(client, data_dir, as_of, cfg):
    """Case for one registry entry. Raises EngineError when its own files contradict each other."""
    found = []

    def say(text):
        if text not in found:
            found.append(text)

    saved = Saved(data_dir, parse_instant(as_of), found)
    notes = _read_notes(saved, client)
    reg = _registry(client, notes, say)
    own = {"gbp_location_id": client.get("gbp_location_id")}
    sources, runs, grids, ids = {}, [], [], own
    row = _evidence(saved, client, say)
    if row:
        sources, runs, grids, ids = _evidence_blocks(row, saved, client, say)
    else:
        say("no evidence file for this Google profile; run collect_evidence.py")
    more, more_grids = _map_grid_runs(saved, client, say)
    runs, grids = sorted(runs + more, key=lambda r: (r["completed_at"], r["run_id"])), grids + more_grids
    if runs:
        scan_ids = {**ids, **({"place_id": client["google_place_id"]} if more else {})}
        sources["scans"] = {"collected_at": runs[-1]["completed_at"], "ids": scan_ids, "runs": runs}
        sources["grids"] = {"collected_at": runs[-1]["completed_at"], "ids": scan_ids, "grids": grids}
        reg["primary_grid"] = runs[-1]["grid_key"]
    elif (client.get("grid") or {}).get("lat") is not None:
        g = client["grid"]
        reg["primary_grid"] = "registry-grid"
        sources["grids"] = {"collected_at": iso(saved.as_of), "ids": own, "grids": [{
            "grid_key": "registry-grid", "size": g["size"], "half_width_km": g["radius_km"],
            "centre": {"ref": f"the {reg['main_town']} centre point", "lat": g["lat"], "lng": g["lng"],
                       "rationale": g.get("centre_source") or "client registry"}}]}

    profile = next(iter(saved.rows("gbp_services", client["slug"])), None)
    if profile:
        saved.used(profile)
        pid, access = profile["body"].get("place_id"), profile["body"].get("has_voice_of_merchant")
        delivery = sources.get("delivery")
        if delivery is None and pid:
            sources["delivery"] = {"collected_at": iso(profile["at"]), "ids": {"place_id": pid}, "faults": [],
                                   "profile_verified": access}
            say("missed calls were not checked; delivery covers the Google profile only")
        elif delivery and not delivery.get("error") and pid and pid == client.get("google_place_id"):
            delivery["profile_verified"] = access
            delivery["collected_at"] = min(delivery["collected_at"], iso(profile["at"]))
    places = {p.get("town") for g in grids for p in g.get("stored_points") or []}
    places |= {t for g in grids for t in (g.get("labels") or {}).values()}
    form = sources.get("onboarding")
    catalogue, from_form = _catalogue(client, notes, form, profile, saved, ids, places, say)
    if catalogue:
        sources["catalogue"] = catalogue
    if form and not form.get("error"):
        if from_form:
            form["services"] = [s for s in form["services"] if s.get("status") in FORM_STATUS]
            form.pop("avoid", None)
        else:
            del sources["onboarding"]
    reg["brand_names"] = _brands(client, notes, (catalogue or {}).get("services") or [], reg["main_town"], say)
    tracked = list(dict.fromkeys([*(client.get("keywords") or []), *(r["query"] for r in runs)]))
    if tracked and catalogue:
        lost = [t for t in tracked if terms.classify(t, catalogue["services"], catalogue["zones"], reg["brand_names"],
                                                     catalogue["known_places"])["withheld"]]
        if lost:
            say("searches already tracked that match no confirmed service, so they cannot be chosen: " + ", ".join(lost)
                + ". If they fit, add them as aliases in the notes file")
    if tracked:
        sources["groundwork"] = {"collected_at": iso(saved.as_of), "ids": own,
                                 "keywords": [{"term": t, "source": "tracked"} for t in tracked]}
    for name, block in (("search_console", _search_console(saved, client, say)),
                        ("volumes", _volumes(saved, client, reg["main_town"], cfg, say))):
        if block:
            sources[name] = block
    return {"schema": CASE_SCHEMA, "registry": reg, "sources": sources,
            "build": {"builder": BUILDER, "notes": found, "inputs": sorted(saved.inputs.values(), key=lambda i: i["file"])}}


def write(case, cases_dir):
    """Replace only a case this builder made. A case put together by hand is never touched."""
    path = os.path.join(cases_dir, case["registry"]["tenant"], "case.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if (json.load(f).get("build") or {}).get("builder") is None:
                raise EngineError("a hand-made case is already there; move it yourself or pass --cases DIR")
    return atomic_write_json(path, case)
