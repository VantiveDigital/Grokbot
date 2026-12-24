"""Contacts, businesses and the links between them. Only exact verified links join; everything else is reported."""
from collections import Counter, defaultdict

from lib.local_seo.util import parse_instant

from .schemas import VERIFIED_LINKS


def resolve(case):
    location = case.get("location")
    rejected, notes = Counter(), []
    requests, tests, seen = [], 0, set()
    for r in sorted(case.get("requests") or [], key=lambda r: (parse_instant(r["occurred_at"]), r["request_id"])):
        if r["request_id"] in seen:
            rejected["repeated_transport"] += 1  # the same submission delivered again
            continue
        seen.add(r["request_id"])
        if r.get("test"):
            tests += 1
            continue
        if location and r.get("location") and r["location"] != location:
            rejected["other_location"] += 1
            continue
        requests.append(r)
    claims = defaultdict(set)
    for r in requests:
        if r.get("contact") and r.get("business"):
            claims[r["contact"]].add(r["business"])
    for l in case.get("links") or []:
        if location and l.get("location") and l["location"] != location:
            rejected["other_location"] += 1
        elif l["basis"] not in VERIFIED_LINKS:
            rejected["unverified_link"] += 1
        else:
            claims[l["contact"]].add(l["business"])
    conflicts = sorted(c for c, b in claims.items() if len(b) > 1)
    business_of = {c: next(iter(b)) for c, b in claims.items() if len(b) == 1}
    review = set()
    for key in ("phone_key", "email_key"):
        groups = defaultdict(set)
        for r in requests:
            if r.get(key) and r.get("contact"):
                groups[r[key]].add(r["contact"])
        for people in groups.values():
            # Same number or address on two contacts: a person to check, never an automatic merge.
            if len(people) > 1 and len({business_of.get(c, c) for c in people}) > 1:
                review.add(tuple(sorted(people)))
    no_contact = sum(1 for r in requests if not r.get("contact"))
    if no_contact:
        notes.append("forms_without_contact")
    if conflicts:
        notes.append("contact_claimed_by_two_businesses")
    return {"requests": requests, "tests_excluded": tests, "business_of": business_of, "conflicts": conflicts,
            "review_pairs": sorted(review), "requests_without_contact": no_contact, "rejected": dict(rejected), "notes": notes}


def unit(identity, contact):
    """The acquisition unit: the verified business, else the contact on its own, marked unresolved."""
    b = identity["business_of"].get(contact)
    return ("business", b) if b else ("contact", contact)
