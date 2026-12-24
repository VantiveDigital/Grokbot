"""Geogrid maths + territory analysis. Ports of Groundwork src/lib/geo/grid.ts and src/lib/rank/territory.ts."""
import math

import requests

KM_PER_DEG_LAT = 110.574
KM_PER_DEG_LNG_EQUATOR = 111.32


def generate_grid(lat, lng, size=7, radius_km=5.0):
    if size < 3 or size % 2 == 0:
        raise ValueError(f"Grid size must be an odd number of at least 3, got {size}")
    if radius_km <= 0:
        raise ValueError("Grid radius must be positive")
    half = (size - 1) / 2
    step = radius_km / half
    km_lng = KM_PER_DEG_LNG_EQUATOR * math.cos(math.radians(lat))
    pts = []
    for row in range(size):
        for col in range(size):
            north = (half - row) * step
            east = (col - half) * step
            pts.append({"row": row, "col": col,
                        "lat": round(lat + north / KM_PER_DEG_LAT, 7),
                        "lng": round(lng + east / km_lng, 7),
                        "distance_km": round(math.hypot(north, east), 3)})
    return pts


def rank_band(position, no_results=False):
    if no_results:
        return 0
    if position is None:
        return 3
    if position <= 3:
        return 1
    if position <= 10:
        return 2
    return 3


def visibility_score(positions):
    if not positions:
        return 0
    total = sum((21 - p) * 5 for p in positions if p is not None and p <= 20)
    return round(total / len(positions))


def name_towns(points):
    """postcodes.io reverse lookup (free). Parish, else ward (district), as Groundwork's nameGridTowns."""
    names = [None] * len(points)
    try:
        for i in range(0, len(points), 100):
            chunk = points[i:i + 100]
            r = requests.post("https://api.postcodes.io/postcodes", timeout=20, json={
                "geolocations": [{"latitude": p["lat"], "longitude": p["lng"], "radius": 2000, "limit": 1} for p in chunk]})
            for j, entry in enumerate((r.json().get("result") or [])):
                hit = ((entry or {}).get("result") or [None])[0]
                name = None
                if hit:
                    parish, ward, dist = hit.get("parish"), hit.get("admin_ward"), hit.get("admin_district")
                    if parish and "unparished" not in parish.lower():
                        name = parish.replace(", unparished area", "")
                    elif ward and dist and ward != dist:
                        name = f"{ward} ({dist})"
                    else:
                        name = ward or dist
                names[i + j] = name or "Open countryside"
    except Exception:
        return [n or "Open countryside" for n in names], False
    return names, True


def analyse_territory(cells, term, scanned_at):
    """analyseTerritory over one keyword's cells (each: town, lat, lng, position, no_results, competitors)."""
    if not cells:
        return None
    clat = sum(c["lat"] for c in cells) / len(cells)
    clng = sum(c["lng"] for c in cells) / len(cells)

    def km(a):
        return math.hypot((a["lat"] - clat) * 110.57, (a["lng"] - clng) * 111.32 * math.cos(math.radians(clat)))

    by = {}
    for c in cells:
        by.setdefault(c.get("town") or "Open countryside", []).append(c)
    towns = []
    for town, group in by.items():
        found = [c for c in group if c["position"] is not None]
        top3 = len([c for c in found if c["position"] <= 3])
        best = min((c["position"] for c in found), default=None)
        leaders = {}
        for c in group:
            first = next((x for x in (c.get("competitors") or []) if x.get("rank") == 1), None)
            if first:
                cur = leaders.setdefault(first["title"], {"n": 0, "reviews": first.get("votes"), "rating": first.get("rating")})
                cur["n"] += 1
        lead = sorted(leaders.items(), key=lambda kv: -kv[1]["n"])[0] if leaders else None
        if all(c.get("no_results") for c in group):
            state = "no-results"
        elif top3 / len(group) >= 0.5:
            state = "winning"
        elif best is not None and best <= 10:
            state = "close"
        elif found:
            state = "behind"
        else:
            state = "absent"
        towns.append({"town": town, "points": len(group), "topThree": top3, "found": len(found), "best": best, "state": state,
                      "leader": {"name": lead[0], "reviews": lead[1]["reviews"], "rating": lead[1]["rating"]} if lead else None,
                      "distanceKm": round(sum(km(c) for c in group) / len(group), 1)})
    towns.sort(key=lambda t: t["distanceKm"])
    counted = [c for c in cells if not c.get("no_results")]
    green = round(len([c for c in counted if c["position"] is not None and c["position"] <= 3]) / len(counted) * 100) if counted else 0
    targets = ([t for t in towns if t["state"] == "close"] + [t for t in towns if t["state"] in ("behind", "absent")])
    targets = [t for t in targets if t["town"] != "Open countryside"][:4]
    rivals = {}
    for c in cells:
        for x in c.get("competitors") or []:
            if (x.get("rank") or 99) > 3:
                continue
            cur = rivals.setdefault(x["title"], {"topThreeAt": 0, "reviews": x.get("votes"), "rating": x.get("rating")})
            cur["topThreeAt"] += 1
    rivals = sorted(({"name": k, **v} for k, v in rivals.items()), key=lambda r: -r["topThreeAt"])[:5]
    return {"term": term, "scannedAt": scanned_at, "greenPct": green, "towns": towns, "targets": targets, "rivals": rivals}
