"""Candidate searches: generate, classify, exclude, cluster, score and choose a small portfolio.

Order (spec section 06): customer language first, then core trade terms, then exclusions,
then clustering. Eligibility runs before scoring, so volume can never rescue an unsuitable
term. Scores rank measurement decisions only; they do not predict rankings or sales.
"""
import math

from .util import norm_text, short_id

EMPLOYMENT = ("job", "jobs", "vacancy", "vacancies", "hiring", "career", "careers", "apprentice", "apprenticeship",
              "salary", "wages", "course", "courses", "training", "recruitment")
DIY = ("diy", "how to", "yourself", "tutorial", "video", "youtube", "step by step")
SUPPLIER = ("supplies", "supplier", "suppliers", "wholesale", "merchant", "merchants", "for sale", "materials",
            "trade counter", "boxes for sale")
INFORMATION = ("what is", "what are", "why", "meaning", "definition", "regulations", "rules", "reddit", "review of",
               "vs ", "versus")
PRICE = ("cost", "costs", "price", "prices", "how much", "rates", "per hour", "calculator")
STRONG_HIRE = ("emergency", "quote", "quotes", "company", "companies", "services", "service", "contractor",
               "contractors", "specialist", "specialists", "near me", "local", "same day", "24 hour", "urgent")
FILLER = {"in", "the", "a", "an", "and", "for", "my", "best", "top", "rated", "reliable", "affordable", "cheap",
          "local", "near", "me", "services", "service", "company", "companies", "uk", "quote", "quotes",
          "emergency", "same", "day", "urgent", "24", "hour", "specialist", "specialists", "contractor", "contractors"}


def _has(text, words):
    padded = f" {text} "
    return any(f" {w.strip()} " in padded or (w.endswith(" ") and f" {w}" in padded) for w in words)


def _find_phrase(text, phrases):
    """Longest phrase (normalised) found at word boundaries."""
    padded = f" {text} "
    best = None
    for p in phrases:
        if p and f" {p} " in padded and (best is None or len(p) > len(best)):
            best = p
    return best


def classify(text, services, zones, brands, known_places):
    """Pure classification of one normalised query."""
    t = norm_text(text)
    out = {"normalised": t, "service_id": None, "intent": "unknown", "geo_scope": "implicit", "place": None,
           "excluded": None, "withheld": None, "branded": False, "residual": []}
    if not t:
        out["excluded"] = "empty"
        return out
    if any(b and _find_phrase(t, [b]) for b in brands):
        out["branded"], out["intent"] = True, "branded"
    alias_map = {}
    for s in services:
        for a in [s["name"], *s.get("aliases", []), *s.get("match_only", [])]:
            alias_map[norm_text(a)] = s["service_id"]
    alias = _find_phrase(t, list(alias_map))
    if alias:
        out["service_id"] = alias_map[alias]
    zone_names = {norm_text(z["name"]): z for z in zones}
    place = _find_phrase(t, list(zone_names) + [norm_text(p) for p in known_places])
    if "near me" in t:
        out["geo_scope"] = "near_me"
    if place:
        out["place"] = place
        out["geo_scope"] = f"explicit:{place}"
    # Residual words show an unresolved place ("roofer blackburn" with no record of Blackburn).
    rest = t
    for piece in (alias, place, "near me"):
        if piece:
            rest = f" {rest} ".replace(f" {piece} ", " ").strip()
    out["residual"] = [w for w in rest.split() if w not in FILLER and not _has(w, PRICE)]
    if _has(t, EMPLOYMENT):
        out["intent"], out["excluded"] = "employment", "employment intent"
    elif _has(t, DIY):
        out["intent"], out["excluded"] = "diy", "do-it-yourself intent"
    elif _has(t, SUPPLIER):
        out["intent"], out["excluded"] = "supplier", "supplier or materials intent"
    elif _has(t, INFORMATION):
        out["intent"], out["excluded"] = "information", "research or information intent"
    elif out["branded"]:
        pass
    elif _has(t, PRICE):
        out["intent"] = "price_research"
    elif alias:
        out["intent"] = "hire"
    if out["excluded"] or out["branded"]:
        return out
    if not alias:
        out["withheld"] = "no confirmed service matches this search"
        return out
    svc = next(s for s in services if s["service_id"] == out["service_id"])
    if svc["priority"] == "declined":
        out["excluded"] = f"service declined by the owner ({svc['name']})"
    elif svc.get("requires_confirmation") and svc.get("capacity") != "confirmed":
        out["withheld"] = f"{svc['name']}: capacity not confirmed"
    elif place and place in zone_names and not zone_names[place]["served"]:
        out["excluded"] = f"area not served ({place})"
    elif place and place not in zone_names:
        out["excluded"] = f"area not served ({place})"
    elif out["residual"]:
        out["withheld"] = f"unrecognised words {out['residual']}; may name an unconfirmed area"
    return out


def generate(services, zones, main_town, sources):
    """Candidates in the spec's order. Each keeps every source that produced it."""
    cands = {}

    def add(text, source, order, extra=None):
        t = norm_text(text)
        if not t:
            return
        c = cands.setdefault(t, {"text": t, "sources": [], "order": order, "first_seen": None})
        c["order"] = min(c["order"], order)
        src = {"source": source, **(extra or {})}
        if src not in c["sources"]:
            c["sources"].append(src)
        fs = (extra or {}).get("first_seen")
        if fs and (c["first_seen"] is None or fs < c["first_seen"]):
            c["first_seen"] = fs

    for q in sources.get("gsc_queries") or []:
        add(q["query"], "search_console", 1, {"impressions": q.get("impressions"), "clicks": q.get("clicks"),
                                               "window": q.get("window"), "first_seen": q.get("first_seen")})
    for q in sources.get("gbp_search_terms") or []:
        add(q["term"], "profile_search_terms", 1, {"count": q.get("count"), "window": q.get("window"),
                                                   "first_seen": q.get("first_seen")})
    for q in sources.get("enquiry_phrases") or []:
        add(q["phrase"], "enquiry", 1, {"ref": q.get("ref"), "first_seen": q.get("first_seen")})
    for s in services:
        if s["priority"] in ("main", "offered"):
            for a in [s["name"], *s.get("aliases", [])][:4]:
                add(a, "core_trade", 2)
                if main_town:
                    add(f"{a} {main_town}", "core_trade", 2)
                add(f"{a} near me", "core_trade", 2)
    for k in sources.get("existing_terms") or []:
        add(k["term"], k.get("source") or "existing", 3, {"origin": k.get("origin")})
    return sorted(cands.values(), key=lambda c: (c["order"], c["text"]))


def _band(value, bands):
    for floor, rating in bands:
        if value >= floor:
            return rating
    return 0


def rate(rep, svc, volumes, scan_stats, cfg, local_sources):
    """0-5 ratings with the observation behind each. None means unknown (excluded from the weight sum)."""
    r, why = {}, {}
    if svc:
        base = {"main": 4, "offered": 3}.get(svc["priority"])
        if base is not None:
            if svc.get("value") == "high":
                base += 1
            elif svc.get("value") == "low":
                base -= 1
            if svc["priority"] == "main" and svc.get("capacity") == "confirmed" and svc.get("value") == "high":
                base = 5
            r["fit"] = max(0, min(5, base))
            why["fit"] = f"{svc['name']}: {svc['priority']}, capacity {svc.get('capacity')}, value {svc.get('value', 'unknown')}"
    intent = rep["intent"]
    if intent == "hire":
        r["intent"] = 5 if _has(rep["normalised"], STRONG_HIRE) or rep["geo_scope"] != "implicit" else 4
        why["intent"] = "asks for a supplier" + (" with a place or urgency cue" if r["intent"] == 5 else "")
    elif intent == "price_research":
        r["intent"], why["intent"] = 2, "price research before hiring"
    vol = volumes.get(rep["normalised"])
    if vol and vol.get("scope_actual") and vol.get("scope_actual") != "United Kingdom" and vol.get("volume") is not None:
        r["demand"] = _band(vol["volume"], cfg["local_volume_bands"])
        why["demand"] = f"{vol['volume']}/month, scope {vol['scope_actual']}, {vol.get('collected_at', '')[:10]}"
    elif local_sources.get("impressions"):
        imp = local_sources["impressions"]
        r["demand"] = 3 if imp >= 100 else 2 if imp >= 20 else 1
        why["demand"] = f"{imp} Search Console impressions for this exact query (site demand, not market size)"
    elif vol and vol.get("volume") is not None:
        why["demand"] = f"local value unknown; national {vol['volume']}/month informs relative interest only"
    st = scan_stats.get(rep["term_key"])
    if st and st.get("exposure") is not None:
        e, p = st["exposure"], st.get("presence")
        if p is not None and p < 0.2:
            r["reachable"] = 1
        elif e >= 0.8:
            r["reachable"] = 2
        elif e >= 0.1:
            r["reachable"] = 5 if (p or 0) >= 0.8 else 4
        else:
            r["reachable"] = 3
        if st.get("legacy"):
            r["reachable"] = min(r["reachable"], 3)
        why["reachable"] = (f"exposure {st['hits']}/{st['valid']}" + (f", pack shown {p:.0%}" if p is not None else "")
                            + (" (legacy combined scan, capped at 3)" if st.get("legacy") else ""))
    n = sum(1 for k in ("gsc", "profile_terms", "enquiry", "local_volume", "scan", "owner_note") if local_sources.get(k))
    r["evidence"] = min(5, n + 1)
    why["evidence"] = f"{n} independent recent local source(s)"
    return r, why


def score(ratings, weights):
    known = {k: v for k, v in ratings.items() if v is not None and k in weights}
    kw = sum(weights[k] for k in known)
    if not kw:
        return None, 0
    total = sum(weights[k] * v / 5 for k, v in known.items())
    return round(100 * total / kw, 1), kw


def band(value, cfg):
    if value is None:
        return "unrated"
    for floor, name in cfg["bands"]:
        if value >= floor:
            return name
    return "weak"


def build_register(tenant, services, zones, brands, known_places, main_town, sources, volumes, scan_stats,
                   overrides, cfg):
    """Every candidate with its classification, cluster, ratings and decision."""
    by_id = {s["service_id"]: s for s in services}
    rows = []
    for cand in generate(services, zones, main_town, sources):
        cls = classify(cand["text"], services, zones, brands, known_places)
        term_id = short_id("term", [tenant, cls["normalised"]])
        row = {"term_id": term_id, "exact_text": cand["text"], "sources": cand["sources"],
               "first_seen": cand["first_seen"], "term_key": cls["normalised"], **cls}
        ov = (overrides or {}).get(term_id) or (overrides or {}).get(cand["text"])
        if ov:
            row["override"] = ov
            if ov.get("action") == "exclude":
                row["excluded"] = f"manual: {ov.get('reason')}"
        rows.append(row)
    clusters = {}
    for row in rows:
        if row["excluded"] or row["withheld"] or row["branded"]:
            continue
        key = (row["service_id"], row["intent"], row["geo_scope"])
        row["cluster_id"] = short_id("clu", [tenant, *key], 10)
        clusters.setdefault(key, []).append(row)
    for row in rows:
        local = {"gsc": any(s["source"] == "search_console" for s in row["sources"]),
                 "profile_terms": any(s["source"] == "profile_search_terms" for s in row["sources"]),
                 "enquiry": any(s["source"] == "enquiry" for s in row["sources"]),
                 "owner_note": any(s["source"] == "owner_note" for s in row["sources"]),
                 "impressions": sum(s.get("impressions") or 0 for s in row["sources"] if s["source"] == "search_console")}
        vol = volumes.get(row["term_key"])
        local["local_volume"] = bool(vol and vol.get("scope_actual") not in (None, "United Kingdom"))
        local["scan"] = row["term_key"] in scan_stats
        if row["excluded"] or row["withheld"] or row["branded"]:
            # Filtered before scoring: an unsupported, unsafe or branded search never earns a score,
            # however much demand it has. Branded searches stay as a diagnostic.
            reason = row["excluded"] or row["withheld"] or "branded search: diagnostic only, never a target"
            row.update(ratings={}, rating_reasons={"filter": reason}, score=None, known_weight=0, band="not_scored",
                       primary_eligible=False, cluster_role="diagnostic" if row["branded"] and not row["excluded"]
                       else "filtered", cluster_variants=None)
            continue
        ratings, why = rate(row, by_id.get(row["service_id"]), volumes, scan_stats, cfg, local)
        s, kw = score(ratings, cfg["weights"])
        row.update(ratings=ratings, rating_reasons=why, score=s, known_weight=kw, band=band(s, cfg),
                   primary_eligible=bool(ratings.get("fit") is not None and ratings.get("intent") is not None
                                         and kw >= cfg["primary_min_known_weight"]))
    for key, members in clusters.items():
        members.sort(key=lambda r: (-(len([x for x in r["sources"] if x["source"] in ("search_console", "enquiry",
                                                                                         "profile_search_terms")])),
                                    -((volumes.get(r["term_key"]) or {}).get("volume") or 0), len(r["normalised"]), r["term_id"]))
        for i, m in enumerate(members):
            m["cluster_role"] = "representative" if i == 0 else "variant"
            m["cluster_variants"] = [x["exact_text"] for x in members] if i == 0 else None
    return rows


def _rank_key(row, services):
    svc = next((s for s in services if s["service_id"] == row["service_id"]), {})
    pref = 1 if svc.get("priority") == "main" else 0
    return (-(row["score"] or -1), -row["known_weight"], -pref, row["term_id"])


def select(register, services, previous_plan, as_of_date, cfg):
    """One anchor and up to N opportunities (one may be an exploration slot)."""
    reps = [r for r in register if not r["excluded"] and not r["withheld"] and not r["branded"]
            and r.get("cluster_role") == "representative"]
    reps.sort(key=lambda r: _rank_key(r, services))
    main_ids = {s["service_id"] for s in services if s["priority"] == "main"}
    log = []
    prev = (previous_plan or {}).get("portfolio") or {}
    anchor = None
    prev_anchor = prev.get("anchor")
    if prev_anchor and (prev.get("review_on") or "") > as_of_date:
        anchor = next((r for r in reps if r["term_id"] == prev_anchor["term_id"]), None)
        if anchor:
            log.append(f"anchor kept through the review cycle until {prev['review_on']}")
        else:
            log.append("previous anchor no longer eligible; history kept, new anchor chosen")
    pinned = next((r for r in reps if (r.get("override") or {}).get("action") == "pin_primary"), None)
    if pinned and not anchor:
        anchor = pinned
        log.append(f"anchor pinned by owner: {pinned['override'].get('reason')}")
    if not anchor:
        anchor = next((r for r in reps if r["service_id"] in main_ids and r["primary_eligible"]), None)
    status = "selected" if anchor and anchor["primary_eligible"] else "provisional"
    if not anchor:
        anchor = next((r for r in reps if r["service_id"] in main_ids), None)
        if anchor:
            log.append("no term has confirmed fit, intent and 75 known weight; anchor is provisional")
        elif not main_ids:
            log.append("no service is confirmed as main by the owner (no onboarding record); no anchor until "
                       "Nik confirms the main services")
    opportunities = []
    used = {(anchor["service_id"], anchor["geo_scope"])} if anchor else set()
    for r in reps:
        if anchor and r["term_id"] == anchor["term_id"]:
            continue
        key = (r["service_id"], r["geo_scope"])
        if key in used or r["service_id"] == (anchor or {}).get("service_id") and r["geo_scope"] == (anchor or {}).get("geo_scope"):
            continue
        if len(opportunities) < cfg["portfolio_opportunities"]:
            opportunities.append(r)
            used.add(key)
    prev_at = (previous_plan or {}).get("as_of")
    fresh = [r for r in reps if prev_at and r["first_seen"] and r["first_seen"] > prev_at
             and r not in opportunities and r is not anchor]
    if fresh and opportunities:
        swapped = opportunities[-1]
        opportunities[-1] = fresh[0]
        fresh[0]["exploration"] = True
        log.append(f"exploration slot: '{fresh[0]['exact_text']}' is new evidence since the last plan; "
                   f"'{swapped['exact_text']}' moved back to the register")
    prev_ids = {t["term_id"] for t in [prev.get("anchor") or {}, *(prev.get("opportunities") or [])] if t}
    now_ids = {t["term_id"] for t in [anchor or {}, *opportunities] if t}
    for removed in sorted(prev_ids - now_ids):
        log.append(f"removed from the portfolio: {removed} (history kept)")
    baseline = next((r for r in reps if r["service_id"] in main_ids and any(s["source"] == "core_trade" for s in r["sources"])
                     and r["geo_scope"].startswith("explicit")), None)
    return {"status": status if anchor else "none", "anchor": anchor, "opportunities": opportunities, "log": log,
            "trade_term_baseline": baseline,
            "differs_from_baseline": bool(anchor and baseline and anchor["term_id"] != baseline["term_id"])}


def term_record(tenant, location_id, row, role, schema_version):
    rationale = row.get("excluded") or row.get("withheld") or "; ".join(
        f"{k} {v}/5" for k, v in sorted((row.get("ratings") or {}).items())) or "no ratings"
    return {"schema_version": schema_version, "tenant": tenant, "location_id": location_id, "term_id": row["term_id"],
            "exact_text": row["exact_text"], "intent": row["intent"], "service_id": row["service_id"],
            "geo_scope": row["geo_scope"], "role": role, "rationale": rationale}


def round_up_cents(usd):
    return math.ceil(round(usd * 100, 6)) / 100
