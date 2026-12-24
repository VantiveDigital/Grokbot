"""Saved toolkit files to a case file. Fictional business, temporary folders, no network."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import collect_evidence  # noqa: E402
import local_seo as cli  # noqa: E402
from lib import grid as legacy_grid  # noqa: E402
from lib.local_seo import casebuild, config, engine, export, identity  # noqa: E402
from lib.local_seo.util import EngineError  # noqa: E402

CFG = config.load()
AS_OF = "2026-12-15T09:00:00Z"
SAVED = "2026-12-14T09:00:00+00:00"
CLIENT = {"slug": "fellside-roofing", "name": "Fellside Roofing", "trade": "Roofing", "town": "Preston", "status": "active",
          "is_client": True, "gbp_location_id": "locations/1", "google_place_id": "place-1", "ghl_location_id": "ghl-1",
          "website": "https://www.fellside.example/", "gbp_phone": "01772 000001", "keywords": ["roofer preston"],
          "grid": {"lat": 53.759, "lng": -2.699, "size": 7, "radius_km": 5, "centre_source": "town centre"}}
POINTS = legacy_grid.generate_grid(53.759, -2.699, 7, 4.0)


def scan_rows(scan, day, hits, failed=0, generation=2):
    """Rows as SCANS_SQL returns them."""
    at = datetime(2026, 12, day, 10, tzinfo=timezone.utc)
    return [{"scan": scan, "at": at, "completed_at": at, "grid_generation": generation, "term": "roofer preston",
             "position": 2 if i < hits else None, "no_results": False, "row": p["row"], "col": p["col"],
             "failed_points": failed, "competitors": [{"rank": r, "title": f"Rival {r}", "placeId": f"r{r}", "votes": 9 * r}
                                                      for r in (1, 2, 3, 4)]} for i, p in enumerate(POINTS)]


ANSWERS = {"services": {"items": [{"name": "Roof repairs", "status": "main"}, {"name": "Guttering", "status": "do"},
                                  {"name": "Solar panels", "status": "dont"}, {"name": "Cladding"}], "avoid": " no asbestos "},
           "areas": {"towns": ["Fulwood"]}, "why": {}, "google": {}}


def groundwork_block(scans, answers=ANSWERS):
    """Runs the real collector function over rows shaped like its queries."""
    def rows(_cur, sql, _params):
        if sql is collect_evidence.SCANS_SQL:
            return scans
        if sql is collect_evidence.GRIDS_SQL:
            return [{"generation": 2, "row": p["row"], "col": p["col"], "lat": p["lat"], "lng": p["lng"], "town": "Ashton"}
                    for p in POINTS]
        if sql is collect_evidence.VIEWS_SQL:
            return [{"viewed": None, "shared": None}]
        return []
    c = {"client_id": "gw-1", "location_id": "loc-1", "grid_size": 7, "grid_radius_km": 9, "lat": 1, "lng": 1, "answers": answers,
         "website_url": None, "reports_enabled": True, "reports_opt_out": False, "reports_since": None, "report_phone": None}
    with mock.patch.object(collect_evidence, "rows", rows):
        block = collect_evidence.groundwork(None, c)
    return json.loads(json.dumps(dict(block, collected_at=SAVED), default=str))


def evidence(scans=None, events=(), slug="fellside", **over):
    out = {"identity": {"client_id": "gw-1", "slug": slug, "name": "Fellside Roofing", "ghl_location_id": "ghl-1",
                        "gbp_location_id": "locations/1", "stripe_subscription_id": "sub-1"},
           "groundwork": groundwork_block(scans or scan_rows("aaaaaaaa1", 13, 20)),
           "google": {"gbp_location_id": "locations/1", "collected_at": SAVED, "reviews": {"total": 15}},
           "ghl": {"location_id": "ghl-1", "collected_at": SAVED, "events": list(events), "limits_hit": []},
           "stripe": {"error": "x", "collected_at": SAVED}, "site": {"url": "https://fellside.example", "collected_at": SAVED}}
    out.update(over)
    return out


def call(i, day, status="completed", kind="call", direction="inbound"):
    return {"id": f"e{i}", "at": f"2026-12-{day:02d}T09:00:00+00:00", "contact": f"c{i}", "type": kind, "direction": direction,
            "status": status, "duration": 60, "kind": "other", "test": False}


def map_grid(hits, errors=(), place="place-1", name="Fellside Roofing"):
    pts = legacy_grid.generate_grid(53.759, -2.699, 7, 5)
    cells = [{**p, "town": "Ashton", "position": None if i in errors else 1 if i < hits else None, "no_results": False,
              "source": "error" if i in errors else "pack" if i < hits else "not_found", "competitors": []}
             for i, p in enumerate(pts)]
    return {"client": "fellside-roofing", "keyword": "roofer preston", "completed_at": "2026-12-12T10:00:00+00:00",
            "grid": {"lat": 53.759, "lng": -2.699, "size": 7, "radius_km": 5}, "target": {"place_id": place, "name": name},
            "cells": cells}


class Build(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = tmp.name

    def put(self, script, slug, body, day="2026-12-14", at=SAVED):
        folder = os.path.join(self.data, script, slug)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{day}.json"), "w", encoding="utf-8") as f:
            json.dump({**body, "_meta": {"generated_at": at}}, f)

    def put_plain(self, kind, slug, body):
        os.makedirs(os.path.join(self.data, kind), exist_ok=True)
        with open(os.path.join(self.data, kind, f"{slug}.json"), "w", encoding="utf-8") as f:
            json.dump(body, f)

    def build(self, client=CLIENT, as_of=AS_OF):
        return casebuild.build(client, self.data, as_of, CFG)

    def run_case(self, case):
        return engine.run_case(case, AS_OF, CFG)

    def test_everything_saved_becomes_a_case_the_engine_accepts(self):
        self.put("evidence", "fellside", evidence(scan_rows("aaaaaaaa1", 1, 20) + scan_rows("bbbbbbbb2", 13, 24)))
        self.put("gbp_services", CLIENT["slug"], {"place_id": "place-1", "has_voice_of_merchant": True,
                                                  "services": ["Solar Panels"], "service_area": []})
        self.put("gsc_performance", CLIENT["slug"], {"site": "sc-domain:fellside.example", "from": "2026-11-14",
                                                     "to": "2026-12-11", "top_queries": [{"query": "roof repairs preston",
                                                                                         "clicks": 2, "impressions": 40}]})
        self.put("keyword_volumes", CLIENT["slug"], {"town": "Preston", "scope": "Preston", "volumes": [
            {"keyword": "roof repairs preston", "search_volume": 170}, {"keyword": "roofer preston", "search_volume": 0}]})
        case = self.build()
        r = self.run_case(case)
        self.assertEqual(r["identity"]["conflicts"], [])
        self.assertEqual({n for n, s in r["sources"].items() if s["status"] == "ok"},
                         {"catalogue", "onboarding", "search_console", "volumes", "grids", "scans", "reviews", "delivery",
                          "enquiry_trends", "groundwork"})
        m = r["measurements"][0]
        self.assertEqual((m["comparison"]["baseline"]["hits"], m["comparison"]["current"]["hits"]), (20, 24))
        self.assertEqual(r["grids"][0]["half_width_km"], 4.0)  # from the points, not the client's current 9 km setting
        self.assertEqual([v["keyword"] for v in case["sources"]["volumes"]["rows"]], ["roof repairs preston"])
        notes = " ".join(r["input_notes"])
        self.assertIn("no volume figure", notes)
        self.assertIn("'Solar Panels' is on the Google profile but the form says they do not do it", notes)
        self.assertIn("## Notes from the saved files", export.brief_markdown(r, None))

    def test_form_answers_are_never_guessed(self):
        self.put("evidence", "fellside", evidence())
        case = self.build()
        got = {s["name"]: s["priority"] for s in case["sources"]["catalogue"]["services"]}
        self.assertEqual(got, {"Roof repairs": "main", "Guttering": "offered", "Solar panels": "declined"})
        notes = " ".join(case["build"]["notes"])
        self.assertIn("1 service(s) on the form were never answered", notes)
        self.assertIn("work to avoid", notes)
        self.assertNotIn("asbestos", json.dumps(case))

    def test_profile_services_stand_in_without_a_form_but_never_as_main(self):
        self.put("evidence", "fellside", evidence(groundwork=groundwork_block([], None)))
        self.put("gbp_services", CLIENT["slug"], {"place_id": "place-1", "has_voice_of_merchant": False,
                                                  "services": ["Roof repair"], "service_area": ["Leyland PR25, UK"]})
        case = self.build()
        r = self.run_case(case)
        self.assertEqual([s["priority"] for s in case["sources"]["catalogue"]["services"]], ["offered"])
        self.assertIn("Leyland", [z["name"] for z in case["sources"]["catalogue"]["zones"]])
        self.assertIsNone(r["portfolio"]["anchor"])
        self.assertEqual(r["decisions"]["primary"]["kind"], "profile_blocked")

    def test_evidence_joins_on_the_profile_id_not_the_slug(self):
        self.put("evidence", "a-different-slug", evidence(slug="a-different-slug"))
        self.put("evidence", "same-name", evidence(identity={**evidence()["identity"], "gbp_location_id": "locations/9"}))
        self.assertEqual(self.build()["sources"]["reviews"]["total"], 15)

    def test_evidence_in_our_folder_for_another_profile_holds_the_client(self):
        body = evidence(identity={**evidence()["identity"], "gbp_location_id": "locations/9"})
        body["google"]["gbp_location_id"] = "locations/9"
        self.put("evidence", CLIENT["slug"], body)
        self.assertEqual(self.run_case(self.build())["status"], "held")

    def test_evidence_mixing_two_clients_is_refused(self):
        body = evidence()
        body["ghl"]["location_id"] = "ghl-someone-else"
        self.put("evidence", "fellside", body)
        with self.assertRaises(EngineError):
            self.build()

    def test_failed_map_grid_lookups_are_unknown_not_misses(self):
        self.put("map_grid", CLIENT["slug"], map_grid(10, errors=(40, 41)))
        cur = self.run_case(self.build())["measurements"][0]["current"]
        self.assertEqual((cur["hits"], cur["valid"], cur["expected"]), (10, 47, 49))

    def test_unknown_groundwork_counter_does_not_turn_gaps_into_misses(self):
        self.put("evidence", "fellside", evidence(scan_rows("aaaaaaaa1", 13, 20, failed=None)))
        self.assertEqual(self.run_case(self.build())["measurements"][0]["current"]["valid"], 20)

    def test_map_grid_for_another_place_is_left_out(self):
        self.put("map_grid", CLIENT["slug"], map_grid(10, place="place-9"))
        case = self.build()
        self.assertNotIn("scans", case["sources"])
        self.assertIn("1 map_grid file(s) left out", " ".join(case["build"]["notes"]))

    def test_old_evidence_without_positions_is_reported(self):
        body = evidence()
        for s in body["groundwork"]["scans"]:
            s.pop("scan")
        self.put("evidence", "fellside", body)
        case = self.build()
        self.assertNotIn("scans", case["sources"])
        self.assertIn("without point positions", " ".join(case["build"]["notes"]))

    def test_source_errors_stay_errors(self):
        gone = {"error": "HTTP 500", "collected_at": SAVED}
        self.put("evidence", "fellside", evidence(google=gone, ghl=gone, groundwork=gone))
        r = self.run_case(self.build())
        self.assertEqual(r["degraded"], ["delivery", "onboarding", "reviews"])

    def test_enquiries_count_only_when_reviewed(self):
        self.put("evidence", "fellside", evidence(events=[call(1, 10), call(2, 11)]))
        case = self.build()
        self.assertNotIn("enquiry_trends", case["sources"])
        self.assertIn("2 enquiries in the last 28 days not reviewed", " ".join(case["build"]["notes"]))
        self.put_plain("labels", "fellside", {"e1": {"category": "genuine"}, "e2": {"category": "other"}})
        self.assertEqual(self.build()["sources"]["enquiry_trends"]["this_period"]["genuine"], 1)

    def test_recent_silent_missed_call_is_a_fault_and_an_old_one_is_not(self):
        self.put("evidence", "fellside", evidence(events=[call(1, 10, "no-answer")]))
        self.assertEqual(self.run_case(self.build())["decisions"]["primary"]["kind"], "delivery_broken")
        old = {**call(1, 10, "no-answer"), "at": "2026-11-20T09:00:00+00:00"}
        self.put("evidence", "fellside", evidence(events=[old]))
        self.assertEqual(self.build()["sources"]["delivery"]["faults"], [])

    def test_files_saved_after_as_of_are_not_used(self):
        self.put("evidence", "fellside", evidence(), at="2026-12-16T09:00:00+00:00")
        self.assertNotIn("reviews", self.build()["sources"])

    def test_notes_add_aliases_and_must_carry_the_profile_id(self):
        self.put("evidence", "fellside", evidence())
        notes = {"gbp_location_id": "locations/1", "nation": "England", "zones": [{"name": "Blackpool", "served": False}],
                 "services": [{"name": "Roof repairs", "aliases": ["roofer"], "value": "high"}]}
        self.put_plain("local_seo_notes", CLIENT["slug"], notes)
        r = self.run_case(self.build())
        self.assertEqual(r["portfolio"]["anchor"]["service_id"], "roof_repairs")
        self.assertIn("roofer preston", [t["exact_text"] for t in r["terms"]["register"] if t["score"]])
        wrong = {**notes, "services": [{"name": "Roof repairs", "capacity": "open"}]}
        self.put_plain("local_seo_notes", CLIENT["slug"], wrong)
        with self.assertRaises(EngineError):
            self.build()
        self.put_plain("local_seo_notes", CLIENT["slug"], {**notes, "gbp_location_id": "locations/9"})
        with self.assertRaises(EngineError):
            self.build()

    def test_tracked_searches_that_match_no_service_are_named(self):
        self.put("evidence", "fellside", evidence())
        case = self.build()
        self.assertIn("match no confirmed service, so they cannot be chosen: roofer preston", " ".join(case["build"]["notes"]))
        proposed = [t["exact_text"] for t in self.run_case(case)["terms"]["register"]]
        self.assertIn("roof repairs preston", proposed)
        self.assertNotIn("roof repair preston", proposed)  # recognised if searched, never invented

    def test_a_trade_word_name_is_not_a_brand(self):
        self.put("evidence", "fellside", evidence())
        self.assertEqual(self.build({**CLIENT, "name": "Local Roofing Services"})["registry"]["brand_names"], [])
        self.assertEqual(self.build()["registry"]["brand_names"], ["Fellside Roofing"])

    def test_volumes_for_another_town_are_not_used(self):
        self.put("keyword_volumes", CLIENT["slug"], {"town": "Blackburn", "scope": "Blackburn", "volumes": [
            {"keyword": "roofer", "search_volume": 90}]})
        self.assertNotIn("volumes", self.build()["sources"])

    def test_a_hand_made_case_is_never_replaced(self):
        with tempfile.TemporaryDirectory() as cases:
            case = self.build()
            casebuild.write(case, cases)
            casebuild.write(case, cases)
            path = os.path.join(cases, CLIENT["slug"], "case.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"schema": "local_seo_case/1"}, f)
            with self.assertRaises(EngineError):
                casebuild.write(case, cases)

    def test_command_builds_the_good_client_and_reports_the_bad_one(self):
        self.put("evidence", "fellside", evidence())
        self.put_plain("local_seo_notes", "broken", {"gbp_location_id": "locations/wrong"})
        bad = {**CLIENT, "slug": "broken", "gbp_location_id": "locations/2", "google_place_id": "place-2"}
        out, cases = io.StringIO(), os.path.join(self.data, "cases")
        with mock.patch.object(cli, "DATA", self.data), mock.patch.object(cli.clients, "active", lambda: [bad, CLIENT]), \
                contextlib.redirect_stdout(out):
            code = cli.main(["build", "--all", "--cases", cases, "--as-of", AS_OF])
        self.assertEqual((code, [c["status"] for c in json.loads(out.getvalue())["cases"]]), (1, ["failed", "built"]))
        self.assertEqual(os.listdir(cases), [CLIENT["slug"]])

    def test_same_files_give_the_same_case(self):
        self.put("evidence", "fellside", evidence())
        self.assertEqual(self.build(), self.build())
        self.assertEqual(identity.resolve(self.build())["conflicts"], [])


if __name__ == "__main__":
    unittest.main()
