"""Local SEO engine: the spec's section 17 QA matrix plus contract checks. Synthetic data only, no network."""
import contextlib
import io
import json
import math
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import local_seo as cli  # noqa: E402
import wake  # noqa: E402
from lib.local_seo import (actions, adapters, collect, compare, competitors, config, engine, examples, export,  # noqa: E402
                           geometry, identity, planner, terms)
from lib.local_seo.ledger import Ledger, ReservationRefused  # noqa: E402
from lib.local_seo.util import EngineError  # noqa: E402
from lib.local_seo.schemas import SCHEMAS, validate  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "seo"
CFG = config.load()
CENTRE = {"ref": "synthetic-centre", "lat": 52.4068, "lng": -1.5197, "rationale": "synthetic"}


def case(rel):
    return adapters.load_case(str(FIX / rel))


def run(rel, as_of=None):
    c = case(rel)
    return engine.run_case(c, as_of or c.get("as_of"), CFG)


def haversine_km(a_lat, a_lng, b_lat, b_lng):
    r = 6371.0088
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def organic(items, keyword="roof repair", status=20000, cost=0.002):
    return {"status_code": status, "cost": cost, "data": {"keyword": keyword, "device": "mobile", "language_code": "en"},
            "result": [{"keyword": keyword, "items": items}] if status == 20000 else None}


def maps(items, status=20000, cost=0.002):
    return {"status_code": status, "cost": cost, "zoom": 17, "result": [{"items": items}] if status == 20000 else None}


TARGET = {"place_id": "place-me", "cid": "111", "phone": "01772 000001", "domain": "me.example", "name": "Fellside Roofing"}
REQ = {"keyword": "roof repair", "lat": 53.7, "lng": -2.7, "device": "mobile", "language": "en", "depth": 10}
RIVALS = [{"type": "local_pack", "title": f"Rival {n}", "cid": str(900 + n), "domain": f"r{n}.example"} for n in range(3)]


def obs(pid, pack_status, status="valid"):
    return {"point_id": pid, "status": status, "pack_status": pack_status}


class Contracts(unittest.TestCase):
    def test_every_schema_has_a_valid_and_an_invalid_example(self):
        self.assertEqual(set(SCHEMAS), {"Location", "Service", "Term", "Grid", "Series", "Observation", "Decision", "Outcome"})
        for name, good, bad in examples.check():
            self.assertEqual(good, [], name)
            self.assertTrue(bad, f"{name} invalid example passed")

    def test_score_worked_example_is_76(self):
        s, kw = terms.score({"fit": 5, "intent": 4, "demand": 3, "reachable": 2, "evidence": 4}, CFG["weights"])
        self.assertEqual((s, kw), (76.0, 100))

    def test_unknown_ratings_leave_the_weight_sum_and_block_primary(self):
        s, kw = terms.score({"fit": 5, "intent": 5, "demand": None, "reachable": None, "evidence": 1}, CFG["weights"])
        self.assertEqual(kw, 65)
        self.assertLess(kw, CFG["primary_min_known_weight"])

    def test_network_is_blocked(self):
        with cli.no_network():
            with self.assertRaises(cli.NetworkBlocked):
                socket.create_connection(("127.0.0.1", 9))
        self.assertIsNot(socket.create_connection, None)

    def test_live_adapter_and_ghl_writer_are_disabled(self):
        with self.assertRaises(collect.DisabledAdapter):
            collect.LiveCollector(CFG).dispatch({})
        with self.assertRaises(Exception):
            collect.GhlWriter().write({})

    def test_legacy_point_rules(self):
        self.assertEqual(collect.legacy_point(2, False, 0)["pack_status"], "legacy_hit")
        miss = collect.legacy_point(7, False, 0)
        self.assertEqual((miss["pack_status"], miss["raw_maps_rank"]), ("legacy_miss", 7))
        self.assertEqual(collect.legacy_point(None, False, 0)["status"], "valid")
        failed = collect.legacy_point(None, False, 3)
        self.assertEqual((failed["status"], failed["pack_null_reason"]), ("error", "legacy_unresolved"))


class QAMatrix(unittest.TestCase):
    # 1
    def test_same_name_in_two_towns_never_merges_or_leaks(self):
        north, bed = run("removals/kestrel-northampton"), run("removals/kestrel-bedford")
        self.assertNotEqual(north["tenant"], bed["tenant"])
        self.assertIn("northampton", north["portfolio"]["anchor"]["text"])
        self.assertIn("bedford", bed["portfolio"]["anchor"]["text"])
        north_text = json.dumps(north["portfolio"]) + json.dumps(north["terms"]["register"])
        bed_text = json.dumps(bed["portfolio"]) + json.dumps(bed["terms"]["register"])
        self.assertNotIn("bedford", north_text.lower())
        self.assertNotIn("northampton", bed_text.lower())
        self.assertEqual(identity.portfolio_collisions([case("removals/kestrel-northampton"),
                                                        case("removals/kestrel-bedford")]), {})

    # 2
    def test_unsupported_high_demand_service_is_excluded_before_scoring(self):
        reg = {r["exact_text"]: r for r in run("removals/kestrel-northampton")["terms"]["register"]}
        piano = reg["piano movers northampton"]
        self.assertTrue(piano["excluded"].startswith("service declined"))
        self.assertIsNone(piano["score"])
        for text in ("removals kettering", "removal jobs northampton", "how to pack a removal van", "removal boxes for sale"):
            self.assertIsNone(reg[text]["score"], text)
            self.assertTrue(reg[text]["excluded"], text)
        self.assertIsNone(reg["office removals northampton"]["score"])
        self.assertIn("capacity not confirmed", reg["office removals northampton"]["withheld"])
        self.assertEqual(reg["kestrel removals reviews"]["cluster_role"], "diagnostic")

    # 3
    def test_national_fallback_keeps_local_unknown_with_scope_visible(self):
        reg = {r["exact_text"]: r for r in run("removals/kestrel-northampton")["terms"]["register"]}
        near = reg["removals near me"]
        self.assertNotIn("demand", near["ratings"])
        self.assertIn("national", near["rating_reasons"]["demand"])
        self.assertFalse(near["primary_eligible"])

    # 4
    def test_5km_7x7_grid(self):
        g = geometry.build_grid("t", "loc", CENTRE, 7, 5.0)
        self.assertEqual(len(g["points"]), 49)
        mid = next(p for p in g["points"] if p["point_id"] == "r3c3")
        self.assertAlmostEqual(mid["lat"], CENTRE["lat"], places=6)
        self.assertAlmostEqual(mid["lng"], CENTRE["lng"], places=6)
        corner = next(p for p in g["points"] if p["point_id"] == "r0c0")
        self.assertAlmostEqual(haversine_km(CENTRE["lat"], CENTRE["lng"], corner["lat"], corner["lng"]), 7.07, delta=0.05)
        self.assertAlmostEqual(g["corner_km"], 7.071, places=2)
        self.assertEqual(g["shape"], "square")

    # 5
    def test_changed_grid_or_query_gives_a_new_series(self):
        g5 = geometry.build_grid("t", "loc", CENTRE, 7, 5.0)
        g4 = geometry.build_grid("t", "loc", CENTRE, 7, 4.0)
        base = compare.series_id(compare.series_spec("t", "loc", TARGET, "roof repair", g5))
        self.assertEqual(base, compare.series_id(compare.series_spec("t", "loc", TARGET, "Roof  Repair", g5)))
        self.assertNotEqual(base, compare.series_id(compare.series_spec("t", "loc", TARGET, "roof repair", g4)))
        self.assertNotEqual(base, compare.series_id(compare.series_spec("t", "loc", TARGET, "roofer", g5)))
        self.assertNotEqual(base, compare.series_id(compare.series_spec("t", "loc", TARGET, "roof repair", g5, device="desktop")))
        masked = geometry.build_grid("t", "loc", CENTRE, 7, 5.0, mask={"rule": "exclude_points", "points": ["r0c0"]})
        self.assertNotEqual(base, compare.series_id(compare.series_spec("t", "loc", TARGET, "roof repair", masked)))

    # 6
    def test_maps_rank_one_after_pack_miss_is_not_a_pack_hit(self):
        o = collect.normalise_point(REQ, organic(RIVALS), maps([{"type": "maps_search", "title": "Fellside", "cid": "111"}]),
                                    TARGET, "2026-12-01T09:00:00Z")
        self.assertEqual(o["pack_status"], "absent")
        self.assertIsNone(o["pack_rank"])
        self.assertEqual((o["maps_status"], o["raw_maps_rank"]), ("found", 1))
        self.assertEqual(o["display_position"], 4)
        self.assertNotIn(o["pack_status"], compare.HIT)

    def test_pack_match_needs_a_stable_id_or_phone_and_domain(self):
        name_only = [{"type": "local_pack", "title": "Fellside Roofing Ltd", "domain": "other.example"}]
        o = collect.normalise_point(REQ, organic(name_only), None, TARGET, "2026-12-01T09:00:00Z")
        self.assertEqual(o["pack_status"], "ambiguous")
        by_cid = [{"type": "local_pack", "title": "Anything", "cid": "111"}]
        self.assertEqual(collect.normalise_point(REQ, organic(by_cid), None, TARGET, "2026-12-01T09:00:00Z")["pack_status"], "hit")

    # 7
    def test_no_pack_and_failed_request_stay_distinct(self):
        no_pack = collect.normalise_point(REQ, organic([{"type": "organic", "title": "x"}]), None, TARGET, "2026-12-01T09:00:00Z")
        failed = collect.normalise_point(REQ, organic([], status=40000), None, TARGET, "2026-12-01T09:00:00Z")
        self.assertEqual((no_pack["status"], no_pack["pack_status"]), ("valid", "no_pack"))
        self.assertEqual((failed["status"], failed["pack_status"]), ("error", "error"))
        m = compare.metrics([{**no_pack, "point_id": "r0c0"}, {**failed, "point_id": "r0c1"}], {"r0c0", "r0c1"})
        self.assertEqual((m["valid"], m["hits"], m["exposure"]), (1, 0, 0.0))
        self.assertEqual(m["missing"], ["r0c1"])

    # 8
    def test_44_of_49_common_points_gives_no_trend(self):
        ids = [f"r{r}c{c}" for r in range(7) for c in range(7)]
        lost = {"r0c0", "r0c6", "r6c0", "r6c6", "r3c0"}
        base = {"run_id": "a", "observations": [obs(p, "absent") for p in ids]}
        cur = {"run_id": "b", "observations": [obs(p, "hit") if p not in lost else obs(p, "error", "error") for p in ids]}
        out = compare.compare(base, cur, set(ids), CFG)
        self.assertEqual(out["common_valid"], 44)
        self.assertIsNone(out["trend"])
        self.assertFalse(out["reliable"])
        full = compare.compare(base, {"run_id": "c", "observations": [obs(p, "hit") for p in ids]}, set(ids), CFG)
        self.assertEqual((full["trend"], full["change_pp"]), ("up", 100.0))

    def test_adjacent_missing_cluster_withholds_even_above_90_percent(self):
        ids = [f"r{r}c{c}" for r in range(7) for c in range(7)]
        gone = {"r0c0", "r0c1", "r0c2"}
        base = {"run_id": "a", "observations": [obs(p, "absent") for p in ids]}
        cur = {"run_id": "b", "observations": [obs(p, "error", "error") if p in gone else obs(p, "hit") for p in ids]}
        out = compare.compare(base, cur, set(ids), CFG)
        self.assertEqual(out["common_valid"], 46)
        self.assertIsNone(out["trend"])

    # 9
    def test_two_workers_one_reservation_left_dispatch_once(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ledger.sqlite3")
            setup = Ledger(path)
            setup.set_funding("dfs", 1.00, 0.005)
            setup.set_cap("run", "run-1", 1.00)
            setup.set_cap("client", "c1", 1.00)
            results, barrier = [], threading.Barrier(2)

            def worker(key):
                barrier.wait()
                try:
                    results.append(Ledger(path).reserve(key, "dfs", "run-1", "c1", 0.004)["fresh"])
                except ReservationRefused:
                    results.append(False)
            threads = [threading.Thread(target=worker, args=(k,)) for k in ("t-1", "t-2")]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual(sorted(results), [False, True])

    # 10
    def test_timeout_and_restart_keep_the_reservation_and_never_charge_twice(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ledger.sqlite3")
            first = Ledger(path)
            first.set_funding("dfs", 1.00, 0.006)
            first.set_cap("run", "run-1", 1.00)
            first.set_cap("client", "c1", 1.00)
            self.assertTrue(first.reserve("task-1", "dfs", "run-1", "c1", 0.004)["fresh"])
            first.mark_uncertain("task-1", "timeout")
            restarted = Ledger(path)
            again = restarted.reserve("task-1", "dfs", "run-1", "c1", 0.004)
            self.assertEqual(again, {"state": "uncertain", "fresh": False})
            with self.assertRaises(ReservationRefused):
                restarted.reserve("task-2", "dfs", "run-1", "c1", 0.004)
            self.assertEqual(restarted.summary("dfs")["uncertain"]["count"], 1)

    def test_no_funding_cap_means_estimate_only(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ReservationRefused):
                Ledger(os.path.join(d, "l.sqlite3")).reserve("k", "dfs", "r", "c", 0.002)

    # 11
    def test_headline_up_and_primary_down_are_both_shown(self):
        c = case("roofing/fellside-roofing")
        result = engine.run_case(c, c["as_of"], CFG)
        text = export.client_preview(result, CFG, c["sources"]["enquiry_trends"].get("this_period"))["text"]
        self.assertIn("from 45 places", text)
        self.assertIn("27 of those places", text)
        self.assertIn("first three at 18", text)
        self.assertIn("fell from 24 to 21", text)
        self.assertNotIn("—", text)
        self.assertEqual(result["portfolio"]["anchor"]["text"], "roofer")

    # 12
    def test_identical_second_run_same_decisions_no_write_no_wake(self):
        path = str(FIX / "roofing" / "fellside-roofing")
        with tempfile.TemporaryDirectory() as d:
            store = export.RunStore(os.path.join(d, "store"))
            r1, _, m1, s1, digest1 = cli.run_one(path, None, CFG, store)
            r2, _, m2, s2, digest = cli.run_one(path, None, CFG, store)
            self.assertTrue(s1["written"])
            self.assertFalse(s2["written"])
            self.assertEqual(m1["run_id"], m2["run_id"])
            self.assertEqual(r1["fingerprint"], r2["fingerprint"])
            self.assertEqual(digest, digest1)  # history is runs strictly before this one, never itself
            db = sqlite3.connect(os.path.join(d, "wake.sqlite3"))
            with db:
                first = wake.gate(db, "care", export.care_items([r1]), 1797300000)
            with db:
                second = wake.gate(db, "care", export.care_items([r2]), 1797300600)
            db.close()
            self.assertEqual(first["wake"], "Client Success")
            self.assertIsNone(second)


class History(unittest.TestCase):
    """The run store as history: partial is normal for real clients, an outage is not."""

    def _copy(self, d, rel, edit=None, name="c"):
        c = case(rel)
        if edit:
            edit(c)
        p = os.path.join(d, name)
        os.makedirs(p, exist_ok=True)
        with open(os.path.join(p, "case.json"), "w", encoding="utf-8") as f:
            json.dump(c, f)
        return p

    def test_partial_run_with_known_gaps_still_keeps_the_anchor(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._copy(d, "roofing/fellside-roofing", lambda c: c["sources"].pop("reviews"))
            store = export.RunStore(os.path.join(d, "s"))
            r1, *_ = cli.run_one(p, "2026-12-14T12:00:00Z", CFG, store)
            self.assertEqual(r1["status"], "partial")
            r2, _, _, _, digest = cli.run_one(p, "2026-12-15T12:00:00Z", CFG, store)
            self.assertTrue(any("anchor kept" in x for x in r2["portfolio"]["log"]))
            self.assertEqual((digest["new"], digest["changed"], digest["resolved"]), ([], [], []))

    def test_run_that_lost_a_source_never_becomes_history(self):
        with tempfile.TemporaryDirectory() as d:
            store = export.RunStore(os.path.join(d, "s"))
            good = self._copy(d, "roofing/fellside-roofing")
            _, _, m1, _, _ = cli.run_one(good, "2026-12-14T12:00:00Z", CFG, store)
            lost = self._copy(d, "roofing/fellside-roofing", lambda c: c["sources"].pop("scans"), "lost")
            r2, _, m2, s2, _ = cli.run_one(lost, "2026-12-15T12:00:00Z", CFG, store)
            self.assertIn("scans", r2["degraded"])
            self.assertTrue(s2["written"])
            self.assertFalse(m2["history_ok"])
            self.assertEqual(store.latest("fellside-roofing")["as_of"], "2026-12-14T12:00:00Z")

    def test_older_rerun_does_not_move_the_pointer_back(self):
        with tempfile.TemporaryDirectory() as d:
            store = export.RunStore(os.path.join(d, "s"))
            p = self._copy(d, "roofing/fellside-roofing")
            cli.run_one(p, "2026-12-15T12:00:00Z", CFG, store)
            cli.run_one(p, "2026-12-14T12:00:00Z", CFG, store)
            self.assertEqual(store.latest("fellside-roofing")["as_of"], "2026-12-15T12:00:00Z")

    def test_two_tenants_claiming_one_profile_are_both_held(self):
        with tempfile.TemporaryDirectory() as d:
            self._copy(d, "removals/kestrel-northampton", name="a")

            def steal(c):
                c["registry"]["place_id"] = case("removals/kestrel-northampton")["registry"]["place_id"]
            self._copy(d, "removals/kestrel-bedford", steal, "b")
            self._copy(d, "roofing/fellside-roofing", name="c")
            clashes = cli.collisions_in(d)
            got = {}
            for n in "abc":
                r, *_ = cli.run_one(os.path.join(d, n), None, CFG, None, collisions=clashes)
                got[r["tenant"]] = r["status"]
            self.assertEqual(got, {"kestrel-northampton": "held", "kestrel-bedford": "held", "fellside-roofing": "complete"})


class Rules(unittest.TestCase):
    CTX = {"tenant": "ten", "location_id": "loc", "schema_version": "local_seo/1", "as_of_date": "2026-12-14"}
    MILESTONE = {"kind": "milestone", "text": "19 reviews.", "target": 19}

    def test_precedence_and_at_most_two_alternatives(self):
        ctx = {**self.CTX, "measurement_gaps": [{"summary": "x", "ref": "r"}], "profile": {"verified": False},
               "weak_services": [{"service_id": "repair", "service_name": "Repair", "term": "t", "evidence": ["r"]}],
               "milestone": self.MILESTONE}
        d = actions.choose(ctx, CFG)
        self.assertEqual(d["primary"]["kind"], "profile_blocked")
        self.assertEqual([a["kind"] for a in d["alternatives"]], ["measurement_gap", "service_fit"])
        broken = actions.choose({**ctx, "delivery_faults": [{"summary": "form down", "ref": "f"}]}, CFG)
        self.assertEqual(broken["primary"]["kind"], "delivery_broken")

    def test_open_action_is_not_repeated(self):
        first = actions.choose({**self.CTX, "milestone": self.MILESTONE}, CFG)["primary"]
        again = actions.choose({**self.CTX, "milestone": self.MILESTONE,
                                "open_actions": [{"issue_id": first["issue_id"], "state": "approved"}]}, CFG)
        self.assertEqual(again["primary"]["kind"], "observe")

    def test_review_milestone(self):
        table = {"rivals": [{"name": "Rival", "key": "k", "third_place_points": 9, "reviews": 18}]}
        self.assertEqual((competitors.milestone(table, 15, CFG)["target"], competitors.milestone(table, 15, CFG)["additional"]), (19, 4))
        self.assertEqual(competitors.milestone(table, 22, CFG)["kind"], "investigate")
        table["rivals"][0]["third_place_points"] = 2
        self.assertEqual(competitors.milestone(table, 15, CFG)["kind"], "habit")
        self.assertEqual(competitors.milestone(table, None, CFG)["kind"], "none")

    def test_verdicts(self):
        up, down = {"reliable": True, "change_pp": 20.0}, {"reliable": True, "change_pp": -12.0}
        self.assertEqual(actions.verdict({"state": "proposed"}, up)[0], "pending")
        self.assertEqual(actions.verdict({"state": "observing"}, up)[0], "promising")
        self.assertEqual(actions.verdict({"state": "observing"}, up, {"before": 8, "after": 4})[0], "mixed")
        self.assertEqual(actions.verdict({"state": "observing", "confounders": ["new adverts"]}, up)[0], "inconclusive")
        self.assertEqual(actions.verdict({"state": "observing"}, down)[0], "no_observed_improvement")
        self.assertEqual(actions.verdict({"state": "observing", "harm_verified": True}, down)[0], "adverse")

    def test_plan_cost_is_worst_path_rounded_up_and_never_signed(self):
        grid = geometry.build_grid("t", "loc", CENTRE, 7, 5.0)
        plan = planner.build("t", "loc", "2026-12-14T12:00:00Z", [{"term_id": f"t{i}", "term_key": f"q{i}", "exact_text": f"q{i}"}
                             for i in range(3)], grid, {}, {f"q{i}": {"scope_actual": "Coventry"} for i in range(3)},
                             "Coventry", "England", CFG, {"limit_usd": 50, "balance_usd": 50})
        self.assertEqual(sum(s["max_lookups"] for s in plan["steps"]), 441)
        self.assertEqual(plan["estimate_usd"], 0.90)  # three scans of 0.294, each rounded up to 0.30
        self.assertIsNone(plan["signature"])
        self.assertIn("live collection disabled in this candidate", plan["blocked_by"])

    def test_volume_scope_follows_the_nation(self):
        self.assertEqual(planner.volume_scopes("Swansea", "Wales")[0], "Swansea,Wales,United Kingdom")
        self.assertIn("nation unknown", planner.volume_scopes("Newport", None)[0])

    def test_mask_removes_points_from_both_denominators(self):
        g = geometry.build_grid("t", "loc", CENTRE, 7, 5.0, mask={"rule": "max_distance_km", "km": 5.0})
        self.assertLess(g["eligible_points"], 49)
        with self.assertRaises(EngineError):
            geometry.build_grid("t", "loc", CENTRE, 7, 5.0, mask={"rule": "exclude_points", "points": ["r9c9"]})

    def test_client_map_matches_the_text_and_hides_coordinates(self):
        c = case("roofing/fellside-roofing")
        r = engine.run_case(c, c["as_of"], CFG)
        p = export.client_preview(r, CFG)
        svg = export.map_svg(r, p)
        ElementTree.fromstring(svg)
        self.assertIn("27 of 45 points", p["map_alt"])
        self.assertEqual(svg.count("\u2713"), 27)
        self.assertNotIn("53.", svg)

    def test_legacy_scans_stay_private_and_separate(self):
        c = case("roofing/fellside-roofing")
        g = c["sources"]["grids"]["grids"][0]["grid_key"]
        pts = [{"point_id": f"r{i}c{j}", "position": 2 if i < 3 else None, "competitors": []} for i in range(7) for j in range(7)]
        c["sources"]["scans"]["runs"] = [{"run_id": f"old-{n}", "method": "legacy", "query": "roofer", "grid_key": g,
                                          "completed_at": f"2026-12-0{n}T12:00:00Z", "failed_points": 0, "points": pts}
                                         for n in (1, 8)]
        r = engine.run_case(c, c["as_of"], CFG)
        p = export.client_preview(r, CFG)
        self.assertEqual(p["mode"], "no_map_legacy")
        self.assertNotIn("21", p["text"])
        self.assertIsNone(export.map_svg(r, p))
        self.assertTrue(all(m["legacy"] for m in r["measurements"]))

    def test_demo_command_needs_no_private_data(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["plan", "--client", "demo", "--offline"])
        self.assertEqual((code, json.loads(out.getvalue())["tenant"]), (3, "fellside-roofing"))


class Safety(unittest.TestCase):
    def test_identity_conflict_is_held(self):
        r = run("removals/kestrel-conflict")
        self.assertEqual(r["status"], "held")
        self.assertTrue(r["identity"]["conflicts"])
        self.assertEqual(export.care_items([r])["items"][0]["priority"], "data_gap")

    def test_broken_case_fails_visibly_with_exit_1(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out.json")
            with open(out, "w", encoding="utf-8") as f:
                stdout, sys.stdout = sys.stdout, f
                try:
                    code = cli.main(["replay", "--fixture", str(FIX / "removals")])
                finally:
                    sys.stdout = stdout
            with open(out, encoding="utf-8") as f:
                cases = {c.get("tenant") or c.get("case"): c for c in json.load(f)["cases"]}
        self.assertEqual(code, 1)
        self.assertEqual(cases["broken-case"]["status"], "failed")
        self.assertEqual(cases["kestrel-conflict"]["status"], "held")

    def test_store_never_overwrites_a_different_run(self):
        c = case("roofing/fellside-roofing")
        result = engine.run_case(c, c["as_of"], CFG)
        man = export.manifest(result, c, "cfg", "rev", result["as_of"])
        with tempfile.TemporaryDirectory() as d:
            store = export.RunStore(d)
            store.save(result, man, {}, "brief")
            with self.assertRaises(Exception):
                store.save({**result, "status": "partial"}, {**man, "result_hash": "different"}, {}, "brief")

    def test_outputs_contain_no_em_dash_or_coordinates(self):
        c = case("roofing/fellside-roofing")
        result = engine.run_case(c, c["as_of"], CFG)
        preview = export.client_preview(result, CFG)
        brief = export.brief_markdown(result, preview)
        self.assertNotIn("—", brief + preview["text"])
        self.assertNotIn("53.7", preview["text"])

    def test_decisions_validate_against_the_contract(self):
        r = run("roofing/fellside-roofing")
        for d in [r["decisions"]["primary"], *(r["decisions"].get("alternatives") or [])]:
            validate("Decision", {k: d[k] for k in SCHEMAS["Decision"]["properties"] if k in d})


if __name__ == "__main__":
    unittest.main()
