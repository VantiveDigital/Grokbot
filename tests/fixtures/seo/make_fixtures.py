"""Writes the synthetic local SEO fixtures. Fictional businesses, fictional ids, no client data.

  python tests/fixtures/seo/make_fixtures.py

removals/          Kestrel Removals (Northampton) plus a same-name business in Bedford, a case
                   with a conflicting id, and an unreadable case. Term selection edge cases.
roofing/           Fellside Roofing (Preston). Two pack-v2 runs built to reproduce the spec's
                   worked example: roof repair 18/45 -> 27/45, roofer 24/45 -> 21/45.
Coordinates are public town centres. Output is deterministic.
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "scripts"))
from lib import grid as legacy_grid  # noqa: E402

COLLECTED = "2026-12-13T09:00:00Z"
AS_OF = "2026-12-14T19:00:00Z"


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write("\n")


def point_ids(size=7):
    return [f"r{r}c{c}" for r in range(size) for c in range(size)]


def by_distance(size=7):
    mid = size // 2
    return sorted(point_ids(size), key=lambda p: (math.hypot(int(p[1:].split("c")[0]) - mid, int(p.split("c")[1]) - mid), p))


def organic(keyword, entries, cost=0.002, status=20000):
    if status != 20000:
        return {"status_code": status, "status_message": "synthetic task error", "cost": 0}
    items = [{"type": "organic", "title": "Some article", "domain": "example.org"}]
    items += [{"type": "local_pack", "is_paid": e.get("paid", False), "title": e["title"], "cid": e.get("cid"),
               "phone": e.get("phone"), "domain": e.get("domain"),
               "rating": {"value": e.get("rating"), "votes_count": e.get("reviews")}} for e in entries]
    return {"status_code": 20000, "cost": cost, "data": {"keyword": keyword, "device": "mobile", "language_code": "en"},
            "result": [{"keyword": keyword, "items": items}]}


def maps(entries, cost=0.002, zoom=13):
    return {"status_code": 20000, "cost": cost, "zoom": zoom,
            "result": [{"items": [{"type": "maps_search", "title": e["title"], "place_id": e.get("place_id"),
                                   "cid": e.get("cid"), "phone": e.get("phone"), "domain": e.get("domain"),
                                   "rating": {"value": e.get("rating"), "votes_count": e.get("reviews")}} for e in entries]}]}


# ------------------------------------------------------------------ roofing
ROOF_TARGET = {"title": "Fellside Roofing", "cid": "100000000001", "phone": "01772 000001", "domain": "fellsideroofing.example",
               "rating": 4.9, "reviews": 15}
RIVALS = [
    {"title": "Ridge and Valley Roofing", "cid": "200000000001", "domain": "ridgevalley.example", "rating": 4.8, "reviews": 64},
    {"title": "Summit Roof Repairs", "cid": "200000000002", "domain": "summitroof.example", "rating": 4.6, "reviews": 31},
    {"title": "Pennine Roof Care", "cid": "200000000003", "domain": "penninecare.example", "rating": 4.7, "reviews": 18},
]
LOOKALIKE = {"title": "Fellside Roofing and Building", "cid": "300000000009", "phone": "01772 999999",
             "domain": "fellside-building.example", "rating": 4.1, "reviews": 3}


def pack_with(target_rank):
    """Three unpaid entries. Pennine is third whenever the client is not."""
    others = [RIVALS[0], RIVALS[1], RIVALS[2]]
    if target_rank is None:
        return others
    return others[:target_rank - 1] + [ROOF_TARGET] + others[target_rank - 1:2]


def roofing_run(run_id, query, completed, hits, errors, no_pack, maps_first=None):
    order = [p for p in by_distance() if p not in errors]
    hit_set = set(order[:hits])
    points = []
    for pid in point_ids():
        if pid in errors:
            points.append({"point_id": pid, "organic": organic(query, [], status=50000)})
            continue
        if pid in no_pack and pid not in hit_set:
            points.append({"point_id": pid, "organic": organic(query, []),
                           "maps": maps([RIVALS[1], LOOKALIKE])})
            continue
        if pid in hit_set:
            rank = 1 + (int(pid.split("c")[1]) % 3)
            points.append({"point_id": pid, "organic": organic(query, [{"title": "Sponsored Roofing", "cid": "999", "paid": True}]
                                                               + pack_with(rank))})
        else:
            m = [ROOF_TARGET, RIVALS[0]] if pid == maps_first else [RIVALS[0], RIVALS[1], ROOF_TARGET]
            points.append({"point_id": pid, "organic": organic(query, pack_with(None)), "maps": maps(m)})
    return {"run_id": run_id, "grid_key": "preston-7x7-5km", "query": query, "method": "pack-v2", "device": "mobile",
            "depth": 10, "completed_at": completed, "flags": [], "points": points}


def roofing_case():
    base_err, cur_err = ["r0c0", "r6c6"], ["r0c6", "r6c0"]
    nopack = ["r0c3", "r6c3"]
    runs = [
        roofing_run("syn-roof-a-repair", "roof repair", "2026-11-14T10:00:00Z", 18, base_err, nopack),
        roofing_run("syn-roof-b-repair", "roof repair", "2026-12-12T10:00:00Z", 27, cur_err, nopack, maps_first="r3c6"),
        roofing_run("syn-roof-a-roofer", "roofer", "2026-11-14T10:05:00Z", 24, base_err, nopack),
        roofing_run("syn-roof-b-roofer", "roofer", "2026-12-12T10:05:00Z", 21, cur_err, nopack),
    ]
    return {
        "schema": "local_seo_case/1", "as_of": AS_OF,
        "registry": {"tenant": "fellside-roofing", "display_name": "Fellside Roofing", "trade": "Roofing",
                     "main_town": "Preston", "nation": "England", "groundwork_client_id": "gw-client-roof-1",
                     "groundwork_location_id": "gw-loc-roof-1", "gbp_location_id": "locations/syn-roof-1",
                     "place_id": "synthetic-place-fellside", "cid": "100000000001", "domain": "fellsideroofing.example",
                     "phone": "01772 000001", "brand_names": ["Fellside Roofing", "Fellside"], "primary_grid": "preston-7x7-5km",
                     "report_recipient_ref": "rr-roof-1", "agency_contact_ref": "ac-roof-1"},
        "sources": {
            "catalogue": {"collected_at": COLLECTED, "ids": {"groundwork_client_id": "gw-client-roof-1"},
                          "services": [
                              {"service_id": "roofing", "name": "Roofing", "aliases": ["roofer", "roofers", "roofing company"],
                               "priority": "main", "capacity": "confirmed", "value": "high", "evidence_ref": "onboarding form"},
                              {"service_id": "roof_repair", "name": "Roof repairs", "aliases": ["roof repair", "roof repairs", "leaking roof"],
                               "priority": "main", "capacity": "confirmed", "value": "medium", "evidence_ref": "onboarding form"},
                              {"service_id": "new_roof", "name": "New roofs", "aliases": ["new roof", "re roofing", "roof replacement"],
                               "priority": "main", "capacity": "confirmed", "value": "high", "evidence_ref": "Nik's call notes"},
                              {"service_id": "guttering", "name": "Guttering", "aliases": ["gutter repair", "gutter cleaning"],
                               "priority": "offered", "capacity": "unknown", "value": "low", "evidence_ref": "website"}],
                          "zones": [{"name": "Preston", "served": True, "source": "onboarding"},
                                    {"name": "Fulwood", "served": True, "source": "onboarding"},
                                    {"name": "Penwortham", "served": True, "source": "onboarding"},
                                    {"name": "Blackpool", "served": False, "source": "Nik"}],
                          "known_places": ["Chorley"],
                          "overrides": {"roofer": {"action": "pin_primary", "reason": "core trade term agreed with the owner",
                                                   "review_date": "2027-01-11"}}},
            "onboarding": {"collected_at": COLLECTED, "ids": {"groundwork_client_id": "gw-client-roof-1"},
                           "services": [{"name": "Roofing", "status": "main"}, {"name": "Roof repairs", "status": "main"},
                                        {"name": "New roofs", "status": "main"}, {"name": "Guttering", "status": "do"}]},
            "search_console": {"collected_at": COLLECTED, "ids": {"domain": "fellsideroofing.example"}, "window": ["2026-11-15", "2026-12-12"],
                               "queries": [{"query": "roof repair preston", "impressions": 140, "clicks": 9},
                                           {"query": "fellside roofing", "impressions": 60, "clicks": 30},
                                           {"query": "roofing jobs preston", "impressions": 12, "clicks": 0}]},
            "volumes": {"collected_at": COLLECTED, "ids": {"groundwork_location_id": "gw-loc-roof-1"},
                        "rows": [{"keyword": "roofer", "volume": 260, "scope_requested": "Preston,England,United Kingdom", "scope_actual": "Preston"},
                                 {"keyword": "roof repair", "volume": 170, "scope_requested": "Preston,England,United Kingdom", "scope_actual": "Preston"}]},
            "grids": {"collected_at": COLLECTED, "ids": {"groundwork_location_id": "gw-loc-roof-1"},
                      "grids": [{"grid_key": "preston-7x7-5km", "size": 7, "half_width_km": 5.0,
                                 "centre": {"ref": "Preston town centre (public)", "lat": 53.759, "lng": -2.699,
                                            "rationale": "main town named on the onboarding form; mobile business, no shopfront"}}]},
            "scans": {"collected_at": "2026-12-12T10:10:00Z", "ids": {"groundwork_location_id": "gw-loc-roof-1"}, "runs": runs},
            "reviews": {"collected_at": COLLECTED, "ids": {"gbp_location_id": "locations/syn-roof-1"}, "total": 15},
            "delivery": {"collected_at": COLLECTED, "ids": {"groundwork_client_id": "gw-client-roof-1"},
                         "faults": [], "profile_verified": True},
            "enquiry_trends": {"collected_at": COLLECTED, "ids": {"groundwork_client_id": "gw-client-roof-1"},
                               "this_period": {"genuine": 5, "window": ["2026-11-15", "2026-12-12"]}},
        },
    }


# ------------------------------------------------------------------ removals
def removals_case(tenant, name, town, ids, lat, lng, brand):
    return {
        "schema": "local_seo_case/1", "as_of": AS_OF,
        "registry": {"tenant": tenant, "display_name": name, "trade": "Removals", "main_town": town, "nation": "England",
                     "groundwork_client_id": ids["gw"], "groundwork_location_id": ids["loc"], "gbp_location_id": ids["gbp"],
                     "place_id": ids["place"], "cid": ids["cid"], "domain": ids["domain"], "phone": ids["phone"],
                     "brand_names": [brand], "primary_grid": f"{town.lower()}-7x7-5km"},
        "sources": {
            "catalogue": {"collected_at": COLLECTED, "ids": {"groundwork_client_id": ids["gw"]},
                          "services": [
                              {"service_id": "man_and_van", "name": "Man and van",
                               "aliases": ["man and van", "man with a van", "man with van", "small removals"],
                               "priority": "main", "capacity": "confirmed", "value": "medium", "evidence_ref": "onboarding form"},
                              {"service_id": "house_removals", "name": "House removals",
                               "aliases": ["house removals", "removals", "removal company", "removals company"],
                               "priority": "main", "capacity": "confirmed", "value": "high", "evidence_ref": "onboarding form"},
                              {"service_id": "office_removals", "name": "Office removals", "aliases": ["office removals", "commercial removals"],
                               "priority": "offered", "capacity": "unknown", "requires_confirmation": True, "value": "unknown",
                               "evidence_ref": "onboarding form ('do', not main)"},
                              {"service_id": "piano", "name": "Piano moving", "aliases": ["piano movers", "piano removals"],
                               "priority": "declined", "capacity": "none", "evidence_ref": "Nik's call notes: no pianos"}],
                          "zones": [{"name": town, "served": True, "source": "onboarding"},
                                    {"name": "Duston", "served": True, "source": "onboarding"},
                                    {"name": "Kingsthorpe", "served": True, "source": "onboarding"},
                                    {"name": "Wellingborough", "served": False, "source": "Nik"}],
                          "known_places": ["Kettering", "Bedford", "Northampton"]},
            "onboarding": {"collected_at": COLLECTED, "ids": {"groundwork_client_id": ids["gw"]},
                           "services": [{"name": "Man and van", "status": "main"}, {"name": "House removals", "status": "main"},
                                        {"name": "Office removals", "status": "do"}, {"name": "Packing", "status": "do"}]},
            "search_console": {"collected_at": COLLECTED, "ids": {"domain": ids["domain"]}, "window": ["2026-11-15", "2026-12-12"],
                               "queries": [{"query": f"removals {town.lower()}", "impressions": 90, "clicks": 4},
                                           {"query": f"man and van {town.lower()}", "impressions": 150, "clicks": 11},
                                           {"query": f"removal jobs {town.lower()}", "impressions": 30, "clicks": 0},
                                           {"query": "how to pack a removal van", "impressions": 25, "clicks": 0},
                                           {"query": f"{brand.lower()} reviews", "impressions": 20, "clicks": 6},
                                           {"query": f"piano movers {town.lower()}", "impressions": 400, "clicks": 1},
                                           {"query": f"office removals {town.lower()}", "impressions": 35, "clicks": 1},
                                           {"query": "removals kettering", "impressions": 15, "clicks": 0},
                                           {"query": "removals wellingborough", "impressions": 12, "clicks": 0},
                                           {"query": "removal boxes for sale", "impressions": 18, "clicks": 0}]},
            "volumes": {"collected_at": COLLECTED, "ids": {"groundwork_location_id": ids["loc"]},
                        "rows": [{"keyword": f"man and van {town.lower()}", "volume": 320,
                                  "scope_requested": f"{town},England,United Kingdom", "scope_actual": town},
                                 {"keyword": f"house removals {town.lower()}", "volume": 210,
                                  "scope_requested": f"{town},England,United Kingdom", "scope_actual": town},
                                 {"keyword": f"piano movers {town.lower()}", "volume": 900,
                                  "scope_requested": f"{town},England,United Kingdom", "scope_actual": town},
                                 {"keyword": "removals near me", "volume": 40500,
                                  "scope_requested": f"{town},England,United Kingdom", "scope_actual": "United Kingdom"}]},
            "grids": {"collected_at": COLLECTED, "ids": {"groundwork_location_id": ids["loc"]},
                      "grids": [{"grid_key": f"{town.lower()}-7x7-5km", "size": 7, "half_width_km": 5.0,
                                 "mask": {"rule": "exclude_points", "points": ["r0c6", "r1c6"], "reason": "reservoir and open water"},
                                 "centre": {"ref": f"{town} town centre (public)", "lat": lat, "lng": lng,
                                            "rationale": "main town on the onboarding form; home address not used"}}]},
            "scans": {"collected_at": "2026-12-10T10:10:00Z", "ids": {"groundwork_location_id": ids["loc"]},
                      "runs": [removals_run(town, ids)]},
            "reviews": {"collected_at": COLLECTED, "ids": {"gbp_location_id": ids["gbp"]}, "total": 9},
            "delivery": {"collected_at": COLLECTED, "ids": {"groundwork_client_id": ids["gw"]}, "faults": [], "profile_verified": True},
        },
    }


def removals_run(town, ids):
    q = f"man and van {town.lower()}"
    target = {"title": "Kestrel Removals", "cid": ids["cid"], "phone": ids["phone"], "domain": ids["domain"], "reviews": 9, "rating": 5}
    rivals = [{"title": "Swift Van Movers", "cid": f"4{ids['cid'][1:]}", "reviews": 40, "rating": 4.6},
              {"title": "Nene Valley Removals", "cid": f"5{ids['cid'][1:]}", "reviews": 22, "rating": 4.8},
              {"title": "Budget Man and Van", "cid": f"6{ids['cid'][1:]}", "reviews": 11, "rating": 4.2}]
    points = []
    inner = set(by_distance()[:9])
    for pid in point_ids():
        pack = ([rivals[0], target, rivals[1]] if pid in inner else rivals)
        points.append({"point_id": pid, "organic": organic(q, pack)})
    return {"run_id": f"syn-rem-{ids['gw']}-1", "grid_key": f"{town.lower()}-7x7-5km", "query": q, "method": "pack-v2",
            "device": "mobile", "depth": 10, "completed_at": "2026-12-10T10:00:00Z", "flags": [], "points": points}


def main():
    nn = {"gw": "gw-client-rem-1", "loc": "gw-loc-rem-1", "gbp": "locations/syn-rem-1", "place": "synthetic-place-kestrel-nn",
          "cid": "700000000001", "domain": "kestrelremovals.example", "phone": "01604 000001"}
    bd = {"gw": "gw-client-rem-2", "loc": "gw-loc-rem-2", "gbp": "locations/syn-rem-2", "place": "synthetic-place-kestrel-bd",
          "cid": "800000000002", "domain": "kestrel-bedford.example", "phone": "01234 000002"}
    write(os.path.join(HERE, "removals", "kestrel-northampton", "case.json"),
          removals_case("kestrel-northampton", "Kestrel Removals", "Northampton", nn, 52.2405, -0.9027, "Kestrel Removals"))
    write(os.path.join(HERE, "removals", "kestrel-bedford", "case.json"),
          removals_case("kestrel-bedford", "Kestrel Removals", "Bedford", bd, 52.1360, -0.4667, "Kestrel Removals"))
    bad = removals_case("kestrel-conflict", "Kestrel Removals", "Northampton", {**nn, "gw": "gw-client-rem-9"}, 52.2405, -0.9027,
                        "Kestrel Removals")
    # Its own verified ids, so the conflict stays inside this account and does not hold the real Kestrel.
    bad["registry"].update(groundwork_location_id="gw-loc-rem-9", place_id="synthetic-place-kestrel-cf",
                           cid="900000000003", gbp_location_id="locations/syn-rem-9")
    bad["sources"]["reviews"]["ids"] = {"gbp_location_id": "locations/syn-rem-OTHER"}
    write(os.path.join(HERE, "removals", "kestrel-conflict", "case.json"), bad)
    os.makedirs(os.path.join(HERE, "removals", "broken-case"), exist_ok=True)
    with open(os.path.join(HERE, "removals", "broken-case", "case.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write('{"schema": "local_seo_case/1", "registry": ')
    write(os.path.join(HERE, "roofing", "fellside-roofing", "case.json"), roofing_case())
    print("fixtures written")


if __name__ == "__main__":
    main()
