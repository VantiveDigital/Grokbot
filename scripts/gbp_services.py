#!/usr/bin/env python3
"""Read a Google profile's categories, services, service area, phone, address and website (read-only),
and optionally compare its services with the services on the client's website.

Rule (Nik): services on the website and the Google profile must match; about 32 on the profile.
Usage:
  venv/bin/python scripts/gbp_services.py --client daz-roofing [--site-services file.txt | --site-services "a,b,c"]
Site services can come from a bot reading the site, one per line. Comparison is case/punctuation
insensitive with simple plural folding. Writes data/gbp_services/<slug>/<date>.json.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, google  # noqa: E402
from lib.common import die, save_json  # noqa: E402

MASK = "name,title,categories,serviceItems,serviceArea,phoneNumbers,storefrontAddress,websiteUri,profile,metadata,openInfo"
TARGET = 32


def norm(s):
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower().replace("&", " and "))
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in s.split()]
    return " ".join(words)


def service_names(loc, cat_names):
    out = []
    for s in loc.get("serviceItems") or []:
        if s.get("freeFormServiceItem"):
            out.append((s["freeFormServiceItem"].get("label") or {}).get("displayName") or "")
        elif s.get("structuredServiceItem"):
            sid = s["structuredServiceItem"].get("serviceTypeId", "")
            out.append(cat_names.get(sid) or sid.replace("job_type_id:", "").replace("_", " "))
    return [x for x in out if x]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True)
    ap.add_argument("--site-services")
    a = ap.parse_args()
    c = clients.get(a.client)
    if not c.get("gbp_location_id"):
        die(f"{c['slug']}: no GBP location id", 0)
    try:
        loc = google.get_location(c["gbp_location_id"], MASK)
    except Exception as e:
        die(f"{c['slug']}: cannot read profile: {e}")
    cats = loc.get("categories") or {}
    primary = cats.get("primaryCategory") or {}
    cat_names = {}
    for cat in [primary] + (cats.get("additionalCategories") or []):
        for st in cat.get("serviceTypes") or []:
            cat_names[st.get("serviceTypeId")] = st.get("displayName")
    services = service_names(loc, cat_names)
    sa = loc.get("serviceArea") or {}
    addr = loc.get("storefrontAddress") or {}
    out = {"client": c["slug"], "title": loc.get("title"), "primary_category": primary.get("displayName"),
           "additional_categories": [x.get("displayName") for x in cats.get("additionalCategories") or []],
           "services": services, "service_count": len(services), "business_type": sa.get("businessType"),
           "service_area": [p.get("placeName") for p in (sa.get("places") or {}).get("placeInfos", [])],
           "phone": (loc.get("phoneNumbers") or {}).get("primaryPhone"), "website": loc.get("websiteUri"),
           "address": {"lines": addr.get("addressLines"), "locality": addr.get("locality"), "postcode": addr.get("postalCode")} if addr else None,
           "description_chars": len((loc.get("profile") or {}).get("description") or ""),
           "place_id": (loc.get("metadata") or {}).get("placeId"), "has_voice_of_merchant": (loc.get("metadata") or {}).get("hasVoiceOfMerchant")}
    if a.site_services:
        site = open(a.site_services).read().splitlines() if os.path.exists(a.site_services) else a.site_services.split(",")
        site = [s.strip() for s in site if s.strip()]
        g, w = {norm(s): s for s in services}, {norm(s): s for s in site}
        out["compare"] = {"site_count": len(site), "on_profile_not_site": [g[k] for k in g if k not in w],
                          "on_site_not_profile": [w[k] for k in w if k not in g], "matched": len([k for k in g if k in w])}
    path = save_json("gbp_services", c["slug"], out)
    print(f"{out['title']}: primary '{out['primary_category']}', {len(out['additional_categories'])} extra categories")
    print(f"  services on profile: {len(services)} (target ~{TARGET}){'  <- short' if len(services) < TARGET - 4 else ''}")
    print(f"  phone {out['phone']}, website {out['website'] or 'NONE'}, {'address hidden' if out['business_type'] == 'CUSTOMER_LOCATION_ONLY' else 'address shown: ' + str((out['address'] or {}).get('postcode'))}")
    print(f"  service area: {', '.join(out['service_area'][:6]) or '-'}{'...' if len(out['service_area']) > 6 else ''}")
    print(f"  description {out['description_chars']} chars; verified/owner access: {out['has_voice_of_merchant']}")
    if "compare" in out:
        cp = out["compare"]
        print(f"  vs site ({cp['site_count']}): {cp['matched']} match; profile-only {len(cp['on_profile_not_site'])}, site-only {len(cp['on_site_not_profile'])}")
        if cp["on_site_not_profile"]:
            print(f"    site-only: {', '.join(cp['on_site_not_profile'][:8])}")
    print(f"  saved {path}")


if __name__ == "__main__":
    main()
