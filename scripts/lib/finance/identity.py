"""Customer to business links. Only verified ids join. Everything else stays visible as a question."""
from collections import defaultdict
from datetime import timedelta

from .money import day
from .schemas import VERIFIED


def resolve(view):
    today = day(view["occurred_before"] - timedelta(microseconds=1))  # the last day inside the view
    claims, clues = defaultdict(set), defaultdict(list)
    for m in view["mappings"]:
        if m["source"] != "stripe" or (m.get("effective_from") and day(m["effective_from"]) > today) or (m.get("effective_to") and day(m["effective_to"]) <= today):
            continue
        if m["basis"] in VERIFIED:
            claims[m["source_ref"]].add(m["business"])
        else:
            clues[m["source_ref"]].append({"business": m["business"], "basis": m["basis"]})
    return {"business_of": {c: next(iter(b)) for c, b in claims.items() if len(b) == 1},
            "ambiguous": sorted(c for c, b in claims.items() if len(b) > 1), "claims": {c: sorted(b) for c, b in claims.items()}, "clues": dict(clues)}


def account(people, customer):
    """(reporting key, is it a confirmed business). Unmatched money keeps its own line."""
    b = people["business_of"].get(customer)
    return (b, True) if b else (f"unmatched:{customer}", False)
