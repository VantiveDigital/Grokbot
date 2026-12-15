# Handover to Codex: local SEO engine

Release candidate `0.1.0-rc2`, 15 December 2026. Built from the 14 December specification. **Stop here for your audit.**
Nothing is deployed, scheduled, pushed, spent or sent.

## What to check out

- Branch `claude/local-seo-engine`, local only. Two commits: `250bd16` is the engine, the next one
  adds the case builder.
- Parent `bab4448`, the tip of `claude/client-success-pilot`. That parallel build is not mine and is not on `main`.
- The spec says `main` was at `2fa41d9`. I found `origin/main` at `409bc62` and `2fa41d9` on `origin/scripts-toolkit`.
  So this branch carries the Client Success commits too. Decide the merge order first.

| Added | |
|---|---|
| `scripts/local_seo.py` | Command line |
| `scripts/lib/local_seo/` | Engine: adapters, identity, terms, geometry, planner, collect, ledger, compare, competitors, actions, export, casebuild, schemas, examples, config, util, engine |
| `tests/test_local_seo.py`, `tests/test_local_seo_build.py`, `tests/fixtures/seo/` | Tests, synthetic cases, generator `make_fixtures.py` |
| `docs/local_seo/` | README, evidence, this file, 24 schema files |

Changed: one pointer each in `TOOLKIT.md` and `scripts/README.md`, and one existing script, `collect_evidence.py`. It now
also saves each scan point's row, column, no-result flag and top three rivals, the failed lookup count, the grid points
and the onboarding services and towns. Nothing was removed. The files grow, and they now hold grid coordinates, so they
must stay in the private folder.
New dependencies: none.

## Repeat the checks

```
python -m unittest discover -s tests
python -m unittest tests.test_local_seo -v
python tests/fixtures/seo/make_fixtures.py        # then "git diff" must show no content change
python scripts/local_seo.py plan --client demo --offline
python scripts/local_seo.py replay --fixture tests/fixtures/seo/roofing
python scripts/local_seo.py replay --fixture tests/fixtures/seo/removals
```

Result on Windows, Python 3.14.2: **120 tests pass** (59 already on the branch, 40 for the engine, 21
for the case builder). Not run on the Linux box.
The roofing replay exits 3. The removals replay exits 1 on purpose: one case is unreadable and one is held.

| Spec section 17 | Test |
|---|---|
| Same name, two towns | `test_same_name_in_two_towns_never_merges_or_leaks` |
| Unsupported, high demand | `test_unsupported_high_demand_service_is_excluded_before_scoring` |
| National fallback | `test_national_fallback_keeps_local_unknown_with_scope_visible` |
| 5 km, 7 x 7 | `test_5km_7x7_grid` |
| Changed grid or query | `test_changed_grid_or_query_gives_a_new_series` |
| Maps first after a pack miss | `test_maps_rank_one_after_pack_miss_is_not_a_pack_hit` |
| No pack against failed request | `test_no_pack_and_failed_request_stay_distinct` |
| 44 of 49 | `test_44_of_49_common_points_gives_no_trend` |
| Two workers, one reservation | `test_two_workers_one_reservation_left_dispatch_once` |
| Timeout and restart | `test_timeout_and_restart_keep_the_reservation_and_never_charge_twice` |
| Headline up, primary down | `test_headline_up_and_primary_down_are_both_shown` |
| Identical second run | `test_identical_second_run_same_decisions_no_write_no_wake` |

## Private pilot

Two real clients, a removals firm and a roofer, from read-only Groundwork queries. Output is in
`VANTIVE_PRIVATE_DIR` (`Desktop/grokbot-private` on Nik's PC), under `data/local_seo/<slug>/`. Names and numbers stay there.

- **Removals:** partial. It chose an anchor term, found no change between the last two scans, and recommends no edits yet.
- **Roofer:** partial, with no anchor. There is no onboarding record, so no service is confirmed as main. The saved
  area list is also older than a later cut to the service area.
- **Both:** only old combined scans exist, so client maps stay off. Volumes, Search Console, reviews, delivery checks and
  enquiry counts were not in the bundles.

Two inputs were assumed. Scan times were not exported, so each is set to midday UTC on the real date. Search aliases for
the services were written by me from the saved service names. Identity rests on the Groundwork client and location ids and
the place ID; phone, domain and cid were not included.

## Case builder

`local_seo.py build` turns saved toolkit files into case files. [README.md](README.md) lists what it reads and how unclear
data is treated. What was checked:

- 21 tests on fictional files, which go through the real collector function where they can. Breaking eight of the
  safety rules on purpose made the tests fail each time.
- Both pilots' scans and forms were put into the collector's layout and built again. All six terms gave the same hits,
  valid points and changes as the hand-built cases.
- The new scan and grid queries ran read-only against the live database and returned full grids.

What was not checked: `collect_evidence.py` itself has not been run since the edit, and `build` has not met a real
`clients.json` or real saved files. Those are on the Linux box. Do that first, for one client, and read the notes.

**It chose a different anchor for the removals firm:** "house removals" in its town, where the hand-built case chose the
plain trade search. The hand-built case had search aliases I wrote; the builder will not invent them. It names the
tracked searches it could not match, so adding them to the notes file settles it.

## Compared with the existing code

| Today | Engine |
|---|---|
| `map_grid.py` and Groundwork `scan.ts` merge pack and Maps into one number, with Maps floored at 4 | Both kept. Maps can never fill a pack gap |
| Groundwork `scan.ts` line 167 records a failed lookup as "not found" | Failed is unknown and leaves the sum |
| Matching asks the pack for a place ID that the provider docs do not list, then falls to phone, domain or part of the name | Verified id, or phone **and** domain. Partial is ambiguous |
| `client_stats.py` line 124 compares any two scans of the same keyword, whatever the grid | Same series only, on points valid in both runs, 90% minimum |
| Pack rivals saved only when ahead of the client | Whole unpaid pack. Old samples are labelled biased |
| `dfs.py` budget: checked, then charged, across 12 threads | One SQLite transaction reserves before dispatch |
| `check_seo.py` aims for about 32 services | No count. Left in place for you to remove, see below |

Worked example (synthetic): of 49 points, 47 were valid in each run and 45 in both. "Roof repair" went from 18 of 45
to 27 of 45 (+20.0 points) and "roofer" from 24 to 21. Counted over all 49, failures would have been read as misses.

Old readers are untouched, and `display_position` keeps the old combined number for them.

## Cost ledger example (synthetic, no money)

Run limit $0.010, each lookup $0.002:

| Step | Result |
|---|---|
| Reserve points 1 to 5 | Reserved |
| Reserve point 6 | Refused, run cap would be exceeded |
| Point 1 confirmed | Charged $0.002 |
| Point 2 timed out | Uncertain, still counted |
| Reserve point 2 again | `fresh: false`, so it must not be sent |
| Point 3 confirmed not charged | Released |

Nothing calls the ledger yet. A refreshed provider balance already has past charges taken off, and the ledger counts them
again. That errs safe, but needs a reset rule before live use.

## Where I left the spec, and why

1. **Matching on cid, not place ID, for the pack.** From the provider docs. Confirm on the first real response.
2. **`check_seo.py` and `client_stats.py` not edited.** The spec also says to protect current automations and to switch
   readers only after parity and review. Both changes are small once you accept the engine.
3. **`dfs.py` not changed.** The ledger is separate until you approve it, so current paid scripts behave as before.
   The race above therefore still exists in them.
4. **Partial runs can be history.** Every real client has some gap, so requiring "complete" would lose the anchor each
   run. Runs with a failed or lost source still cannot.
5. **The removals fixture is partial, not complete,** as it has no enquiry data.

## Bugs found by my own checks, now fixed and tested

- Declined services were scored, though never chosen.
- A rerun read its own output as history.
- Missing sources did not make a run partial.
- Partial runs were never used as history.
- The check for two clients sharing one profile existed but was not called.
- Rerunning an old date moved the "latest" pointer back.

## Not built

- Live collection and GHL writes: both raise.
- Extending Groundwork's trial records. The experiment contract exists in Python only.
- Reading the new output into the monthly report.

## Risks when this is adopted

- **New baseline.** Old and new scans cannot be compared, so every client restarts at a starting measurement.
- **Numbers may fall.** Stricter matching and no Maps fill-in can lower counts with no real change. Tell Nik first.
- **Two slugs.** The same client can have different slugs in the registry and Groundwork. `build` joins on the Google
  profile id, so this is safe, but `collect_evidence.py` must be given the Groundwork slug.
- **Old evidence files.** Those saved before this change have no point positions. `build` says so and leaves their scans
  out until the collector is run again.
- **Two scanners.** Groundwork still scans on its own cycle. Pick one owner before any paid run.

## For Nik to decide

| Question | Current setting |
|---|---|
| `AGENTS.md` says to defer the keyword and grid project, and this spec asks for it. Which stands? | Built offline, not adopted |
| Shortest gap between compared scans? Client Success uses 7 days, the spec says none | None. The pilot compared scans 1 and 3 days apart, too close to mean much |
| Are the scoring weights and search volume bands sensible? | Spec weights, my bands. Untested |
| What are the roofer's main services and current towns? | Unknown, so no anchor |
| Is the chosen anchor right for the removals firm? | Scoring picked a different term from the plain trade choice |
| May clients see maps from old scans? | No |
| Is a paid baseline worth it? At planning rates, $0.78 and $1.08 for the two pilots, worst case | Not approved |

## Groundwork report map, 15 December 2026

Groundwork branch `feat/local-report-view` (live since 15 Dec 2026, `dpl_4yfZMMej`) changes how saved positions are read. Full notes, checks
and rollback are in its `docs/report-map-release-a.md`.

- A saved position of 1 to 3 is Google Search. 4 or more is Google Maps floored to 4; the real Maps order is `target.rank`.
  Scans started before 27 Sep 2026 00:50 UTC are Maps only. Never average the two.
- `collect_evidence.py` exports `position` without `target`, so its 4s cannot be read as a Maps order. Not changed here.
- `scripts/lib/report.py` still says "you're 4th on Google Maps" from that position. It is not the sender, but do not reuse
  its map wording until it reads `target.rank`.
- New scans also carry `rank_snapshots.observation`.
- Checked here: `python -m unittest discover -s tests`, 292 pass. Only this section was added.
