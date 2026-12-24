"""Writes the synthetic evidence used by test_client_success.py. No real client, number or record.

  python tests/fixtures/client_success/make_fixture.py
"""
import json
from pathlib import Path

AT = "2026-12-14T18:00:00+00:00"
LOC = "loc-synthetic"


def event(i, at, contact, kind, direction="inbound", status="completed", duration=None, text="other"):
    return {"id": i, "at": f"2026-12-{at}:00+00:00", "contact": contact, "type": kind, "direction": direction,
            "status": status, "duration": duration, "kind": text, "test": False}


def scan(at, found, top3, total=49):
    positions = [2] * top3 + [8] * (found - top3) + [None] * (total - found)
    return {"at": at, "grid_generation": 0, "size": 7, "radius_km": 5.0, "centre": "52.0,-1.5",
            "provider": "dataforseo", "terms": {"removals sampletown": [{"position": p} for p in positions]}}


evidence = {
    "identity": {"client_id": "c-1", "slug": "sample-removals", "name": "Sample Removals", "first_name": "Sam",
                 "town": "Sampletown", "ghl_location_id": LOC, "gbp_location_id": "locations/1",
                 "stripe_subscription_id": "sub_synthetic"},
    "groundwork": {"client_id": "c-1", "collected_at": AT, "work_done": ["website built"], "trends": {},
                   "scans": [scan("2026-11-15T10:00:00+00:00", 0, 0), scan("2026-12-08T10:00:00+00:00", 14, 1)],
                   "reporting": {"reports_enabled": True, "opted_out": False, "reports_since": "2026-11-16",
                                 "live_since": "2026-11-16", "recipient_verified": True, "viewed": None, "sends": []}},
    "stripe": {"subscription_id": "sub_synthetic", "collected_at": AT, "status": "trialing", "amount": 19700,
               "period_end": "2026-12-19T09:00:00+00:00"},
    "ghl": {"location_id": LOC, "collected_at": AT, "from": "2026-11-01", "to": "2026-12-14", "limits_hit": [], "events": [
        # one homeowner: two calls, then a form and a chat about the same job
        event("e1", "10T10:00", "home", "call", status="completed", duration=120),
        event("e2", "10T15:00", "home", "call", status="completed", duration=60),
        event("e3", "11T09:00", "home", "form"),
        event("e4", "11T09:30", "home", "chat"),
        event("e5", "11T12:00", "supplier", "call", duration=90),
        event("e6", "12T12:00", "hangup", "call", status="no-answer"),
        event("e7", "12T12:00", "hangup", "sms", "outbound", "delivered", text="textback"),
        event("e8", "12T12:01", "hangup", "sms", "outbound", "delivered", text="native_textback"),
    ]},
    "google": {"gbp_location_id": "locations/1", "collected_at": AT, "from": "2026-11-16", "to": "2026-12-11",
               "calls": 0, "websiteClicks": 1, "views": 92,
               "reviews": {"total": 8, "rating": 5.0, "unreplied": 0, "third_place_typical": 87}},
    "site": {"url": "https://example.test/", "collected_at": AT, "unsupported_claims": [], "claims_to_check": []},
}
labels = {"home": {"category": "genuine", "reason": "asked for a house move", "confidence": "high"},
          "supplier": {"category": "other", "reason": "supplier", "confidence": "high"}}

if __name__ == "__main__":
    here = Path(__file__).parent
    (here / "evidence.json").write_text(json.dumps(evidence, indent=1) + "\n", encoding="utf-8")
    (here / "labels.json").write_text(json.dumps(labels, indent=1) + "\n", encoding="utf-8")
