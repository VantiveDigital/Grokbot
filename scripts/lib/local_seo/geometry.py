"""Analysis grids: point sets, masks and fingerprints.

Coordinates come from lib.grid.generate_grid (the Groundwork port) so a new grid is
point-for-point identical to the scanner's. The grid is a SQUARE: half_width_km is the
distance from the centre to each edge along an axis, so corners sit at about
half_width * sqrt(2). It is never described as a circle.
"""
import math

from .. import grid as legacy_grid
from .util import EngineError, coord, sha256_of, short_id

GENERATOR = "lib.grid.generate_grid/1"
UK_BOUNDS = {"lat": (49.8, 60.95), "lng": (-8.75, 1.85)}


def spacing_km(size, half_width_km):
    return 2 * half_width_km / (size - 1)


def corner_km(half_width_km):
    return round(half_width_km * math.sqrt(2), 3)


def sector(row, col, size):
    """Plain label for a point when no place name is stored: 'centre', 'north-west, outer'."""
    mid = size // 2
    ns = "north" if row < mid else "south" if row > mid else ""
    ew = "west" if col < mid else "east" if col > mid else ""
    if not ns and not ew:
        return "centre"
    ring = "outer" if max(abs(row - mid), abs(col - mid)) == mid else "inner"
    return f"{'-'.join(x for x in (ns, ew) if x)}, {ring}"


def mask_hash(mask):
    return short_id("mask", mask or {"rule": "none"})


def _apply_mask(points, mask):
    if not mask or mask.get("rule") == "none":
        return points
    rule = mask.get("rule")
    if rule == "exclude_points":
        drop = set(mask.get("points") or [])
        unknown = drop - {p["point_id"] for p in points}
        if unknown:
            raise EngineError(f"mask names points outside the grid: {sorted(unknown)}")
        for p in points:
            if p["point_id"] in drop:
                p["included"], p["inclusion_rule"] = False, f"excluded: {mask.get('reason', 'unserved')}"
        return points
    if rule == "max_distance_km":
        limit = float(mask["km"])
        for p in points:
            if p["distance_km"] > limit + 1e-9:
                p["included"], p["inclusion_rule"] = False, f"beyond {limit} km"
        return points
    raise EngineError(f"unknown mask rule {rule!r}")


def build_grid(tenant, location_id, centre, size, half_width_km, mask=None, labels=None):
    """centre: {"ref", "lat", "lng", "rationale"}. Coordinates stay in private output only."""
    if not isinstance(size, int) or size < 3 or size % 2 == 0:
        raise EngineError(f"grid size must be an odd integer of at least 3, got {size}")
    if half_width_km <= 0:
        raise EngineError("half width must be positive")
    lat, lng = float(centre["lat"]), float(centre["lng"])
    if not (UK_BOUNDS["lat"][0] <= lat <= UK_BOUNDS["lat"][1] and UK_BOUNDS["lng"][0] <= lng <= UK_BOUNDS["lng"][1]):
        raise EngineError("grid centre outside UK bounds")
    raw = legacy_grid.generate_grid(lat, lng, size, half_width_km)
    points = []
    for p in raw:
        pid = f"r{p['row']}c{p['col']}"
        points.append({"point_id": pid, "row": p["row"], "col": p["col"], "lat": coord(p["lat"]), "lng": coord(p["lng"]),
                       "distance_km": p["distance_km"], "included": True, "inclusion_rule": "inside square",
                       "area_label": (labels or {}).get(pid) or sector(p["row"], p["col"], size)})
    points = _apply_mask(points, mask)
    for p in points:
        if not (UK_BOUNDS["lat"][0] <= p["lat"] <= UK_BOUNDS["lat"][1] and UK_BOUNDS["lng"][0] <= p["lng"] <= UK_BOUNDS["lng"][1]):
            raise EngineError(f"grid point {p['point_id']} outside UK bounds")
    if len({(p["lat"], p["lng"]) for p in points}) != len(points):
        raise EngineError("duplicate grid points")
    ordered = [[p["point_id"], p["lat"], p["lng"], p["included"]] for p in points]
    mh = mask_hash(mask)
    point_hash = short_id("pts", ordered, 16)
    grid_id = short_id("grid", {"tenant": tenant, "location": location_id, "generator": GENERATOR,
                                "centre": [coord(lat), coord(lng)], "size": size, "half_width_km": half_width_km,
                                "mask": mh, "points": point_hash}, 16)
    return {"grid_id": grid_id, "tenant": tenant, "location_id": location_id, "centre_ref": centre.get("ref") or "unlabelled",
            "centre_rationale": centre.get("rationale") or "not recorded", "size": size, "half_width_km": half_width_km,
            "spacing_km": round(spacing_km(size, half_width_km), 3), "corner_km": corner_km(half_width_km),
            "shape": "square", "mask": mask or {"rule": "none"}, "mask_hash": mh, "point_hash": point_hash,
            "points": points, "eligible_points": sum(1 for p in points if p["included"])}


def grid_from_points(tenant, location_id, centre_ref, rows, size, half_width_km, rationale):
    """Rebuild a grid from stored points (Groundwork grid_points) and check parity with the generator."""
    pts = sorted(rows, key=lambda r: (r["row"], r["col"]))
    if len(pts) != size * size:
        raise EngineError(f"stored grid has {len(pts)} points, expected {size * size}")
    centre = pts[len(pts) // 2]
    labels = {f"r{r['row']}c{r['col']}": r.get("town") for r in pts}
    g = build_grid(tenant, location_id, {"ref": centre_ref, "lat": centre["lat"], "lng": centre["lng"], "rationale": rationale},
                   size, half_width_km, None, labels)
    worst = 0.0
    for p, r in zip(g["points"], pts):
        worst = max(worst, abs(p["lat"] - float(r["lat"])) * 110.574, abs(p["lng"] - float(r["lng"])) * 70)
    g["parity_max_km"] = round(worst, 4)
    if worst > 0.05:
        raise EngineError(f"stored points differ from the generator by {worst:.3f} km")
    return g


def adjacency_clusters(point_ids):
    """Orthogonally connected components among point ids like r3c4."""
    cells = set()
    for pid in point_ids:
        r, c = pid[1:].split("c")
        cells.add((int(r), int(c)))
    seen, comps = set(), []
    for cell in sorted(cells):
        if cell in seen:
            continue
        stack, comp = [cell], []
        seen.add(cell)
        while stack:
            r, c = stack.pop()
            comp.append(f"r{r}c{c}")
            for n in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if n in cells and n not in seen:
                    seen.add(n)
                    stack.append(n)
        comps.append(sorted(comp))
    return comps


def fingerprint(grid):
    return sha256_of({"grid": grid["grid_id"], "points": grid["point_hash"], "mask": grid["mask_hash"]})
