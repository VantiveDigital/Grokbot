#!/usr/bin/env python3
"""Google profile health audit (read-only): verification / owner state, posts and photos counts,
last post date, description, hours, categories, services, website, phone, reviews and replies.
The profile half of Groundwork's audit score, as plain checks with a 0-100 score.
Usage:
  venv/bin/python scripts/gbp_audit.py [--client slug]
Writes data/gbp_audit/<slug>/<date>.json.
"""
import argparse
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, google  # noqa: E402
from lib.common import redact, save_json  # noqa: E402

VER = "https://mybusinessverifications.googleapis.com/v1"
MASK = "name,title,categories,serviceItems,phoneNumbers,websiteUri,regularHours,profile,metadata,openInfo,serviceArea"
# (key, points, test, fix)
CHECKS = [
    ("verified", 20, "Verified and we can manage it", "Finish Google verification"),
    ("description", 10, "Description of 250+ characters", "Write a fuller description"),
    ("hours", 5, "Opening hours set", "Add opening hours"),
    ("categories", 10, "Primary + 2 or more extra categories", "Add relevant extra categories"),
    ("services", 15, "About 32 services listed (28+)", "Add services to reach ~32 (match the website)"),
    ("website", 5, "Website linked", "Link the website"),
    ("photos", 10, "10+ photos", "Upload more job photos"),
    ("posts", 10, "A post in the last 14 days", "Post an update"),
    ("replies", 15, "Every review replied to", "Reply to unanswered reviews"),
]


def count_pages(url, key, params=None, cap=10):
    n, page, last = 0, None, None
    for _ in range(cap):
        j = google.get(url, {**(params or {}), "pageSize": 100 if key == "mediaItems" else 100, **({"pageToken": page} if page else {})})
        items = j.get(key, [])
        n += len(items)
        if key == "localPosts" and items and last is None:
            last = max(i.get("createTime", "") for i in items)
        page = j.get("nextPageToken")
        if not page:
            return n, last, j
    return n, last, j


def audit(c):
    loc_id = c["gbp_location_id"]
    lid = loc_id.split("/")[-1]
    acct = c.get("gbp_account_id") or "accounts/114958260050975433016"
    loc = google.get_location(loc_id, MASK)
    out = {"client": c["slug"], "title": loc.get("title"), "errors": {}}
    try:
        v = google.get(f"{VER}/locations/{lid}/VoiceOfMerchantState")
        out["voice_of_merchant"] = v.get("hasVoiceOfMerchant", False)
        out["verification_state"] = ("ok" if v.get("hasVoiceOfMerchant") else "needs " + ", ".join(k for k in v if k not in ("hasVoiceOfMerchant", "hasBusinessAuthority")) or "unknown")
    except Exception as e:
        out["errors"]["verification"] = redact(e)[:120]
        out["voice_of_merchant"] = (loc.get("metadata") or {}).get("hasVoiceOfMerchant")
    base = f"{google.V4}/{acct}/locations/{lid}"
    try:
        out["posts"], last, _ = count_pages(base + "/localPosts", "localPosts")
        out["last_post"] = last[:10] if last else None
    except Exception as e:
        out["errors"]["posts"] = redact(e)[:120]
    try:
        n, _, j = count_pages(base + "/media", "mediaItems")
        out["photos"] = j.get("totalMediaItemCount", n)
    except Exception as e:
        out["errors"]["photos"] = redact(e)[:120]
    try:
        rv = google.get(base + "/reviews", {"pageSize": 50})
        revs = rv.get("reviews", [])
        out["reviews"] = rv.get("totalReviewCount", 0)
        out["rating"] = rv.get("averageRating")
        out["unreplied_recent"] = sum(1 for r in revs if not r.get("reviewReply"))
    except Exception as e:
        out["errors"]["reviews"] = redact(e)[:120]
    cats = loc.get("categories") or {}
    out["described_services"] = sum(
        bool((item.get("structuredServiceItem") or {}).get("description") or
             ((item.get("freeFormServiceItem") or {}).get("label") or {}).get("description"))
        for item in (loc.get("serviceItems") or []))
    out.update(description_chars=len((loc.get("profile") or {}).get("description") or ""), hours=bool(loc.get("regularHours")),
               extra_categories=len(cats.get("additionalCategories") or []), services=len(loc.get("serviceItems") or []),
               website=loc.get("websiteUri"), phone=(loc.get("phoneNumbers") or {}).get("primaryPhone"),
               open_status=(loc.get("openInfo") or {}).get("status"))
    days_since_post = None
    if out.get("last_post"):
        days_since_post = (datetime.now(timezone.utc).date() - datetime.fromisoformat(out["last_post"]).date()).days
    passed = {"verified": out.get("voice_of_merchant") is True, "description": out["description_chars"] >= 250, "hours": out["hours"],
              "categories": out["extra_categories"] >= 2, "services": out["services"] >= 28, "website": bool(out["website"]),
              "photos": (out.get("photos") or 0) >= 10, "posts": days_since_post is not None and days_since_post <= 14,
              "replies": out.get("unreplied_recent", 1) == 0}
    unknown = {"photos": "photos" in out["errors"], "posts": "posts" in out["errors"], "replies": "reviews" in out["errors"]}
    out["checks"] = [{"check": k, "points": p, "pass": passed[k], "unknown": unknown.get(k, False), "fix": fx} for k, p, _, fx in CHECKS]
    known = [x for x in out["checks"] if not x["unknown"]]
    out["score"] = round(100 * sum(x["points"] for x in known if x["pass"]) / max(1, sum(x["points"] for x in known)))
    out["days_since_post"] = days_since_post
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    a = ap.parse_args()
    cs = [clients.get(a.client)] if a.client else clients.active()
    print("Google profile audit")
    for c in cs:
        if not c.get("gbp_location_id"):
            print(f"  {c['name']}: no Google profile on file")
            continue
        try:
            r = audit(c)
        except Exception as e:
            print(f"  {c['name']}: ERROR {redact(e)[:100]}")
            continue
        save_json("gbp_audit", c["slug"], r)
        fails = [x["fix"] for x in r["checks"] if not x["pass"] and not x["unknown"]]
        print(f"  {c['name']}: {r['score']}/100; {r['services']} services, {r.get('photos', '?')} photos, {r.get('posts', '?')} posts "
              f"(last {r.get('last_post') or 'never'}), {r.get('unreplied_recent', '?')} unreplied"
              + (f" | fix: {'; '.join(fails[:3])}" if fails else "") + (f" | unknown: {', '.join(r['errors'])}" if r["errors"] else ""))


if __name__ == "__main__":
    main()
