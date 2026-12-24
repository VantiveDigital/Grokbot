# Local SEO engine (offline release candidate)

Decides which searches matter for a client, where to measure them, what to do next and whether it helped.
It reads saved records only. It cannot use the network, spend, send, or write to GHL or Google.

Status: waiting for Codex's independent check. Not scheduled, not deployed, not read by any other script.
See [HANDOVER.md](HANDOVER.md) for the audit trail and [EVIDENCE.md](EVIDENCE.md) for the research.

## Commands

```
python scripts/local_seo.py build      --client <slug> | --all      # saved toolkit files to case files
python scripts/local_seo.py plan       --client demo --offline      # synthetic roofer, needs no private data
python scripts/local_seo.py compare    --client <slug>
python scripts/local_seo.py brief      --client <slug> [--no-save]  # the only single-client command that saves
python scripts/local_seo.py replay     --fixture tests/fixtures/seo/removals
python scripts/local_seo.py portfolio                               # every private case, saved
python scripts/local_seo.py care-items                              # changed issues in wake.py's input format
```

Useful options: `--as-of 2026-12-15T08:00:00Z`, `--case PATH`, `--store DIR`, `--config FILE.json`.

| Exit | Meaning |
|---|---|
| 0 | Nothing to act on |
| 3 | Something to review (an action, or a partial result) |
| 1 | Incomplete: a held identity, an unreadable case, or an error. Other clients still appear in the output |

stdout is JSON. stderr has short redacted messages. `care-items` and `build` return 0 or 1 only.

## Where things live

| What | Where |
|---|---|
| Input | `<VANTIVE_PRIVATE_DIR>/data/local_seo_cases/<slug>/case.json` |
| Nik's decisions, optional | `<VANTIVE_PRIVATE_DIR>/data/local_seo_notes/<slug>.json` |
| Output | `<VANTIVE_PRIVATE_DIR>/data/local_seo/<slug>/runs/<run_id>/` |
| Code | `scripts/lib/local_seo/`, `scripts/local_seo.py` |
| Record contracts | `docs/local_seo/schemas/` (schema, valid and invalid example for each) |

`VANTIVE_PRIVATE_DIR` must be set for real clients. Without it the toolkit falls back to the ignored `data/` folder
in the checkout. `replay` and `demo` use a new temporary folder each time.

Each run folder holds `result.json`, `brief.md` (Nik only), `client_preview.json`, `client_map.svg` (only when a map is
fair to show) and `manifest.json` (input hashes, config hash, code revision, previous run).
A run folder is written once and never overwritten. The run id covers the inputs, settings, code, as-of time and the
run before it, so the same question gives the same id and changed code gives a new one.

`latest_success.json` points at the newest run fit to be history. Known gaps are fine. A held identity, a failed
source, or losing a source the last good run had is not: that run is kept for diagnosis only.

## Case file

`schema` is `local_seo_case/1`. `registry` holds the verified ids. Every block in `sources` is optional and needs
`collected_at` (UTC) and `ids` (the ids it was read under). The full list is at the top of `adapters.py`; the two
fixture folders are working examples.

- A block whose id disagrees with the registry holds that client.
- A block that shares no verified id is left out and reported.
- Two clients claiming the same verified id are both held.
- Missing means unknown. It is never read as zero.

## Building case files

`build` reads `clients.json` and files the toolkit has already saved. It collects nothing itself, so run the normal
read-only scripts first. `collect_evidence.py` matters most. It takes the Groundwork slug, which can differ from the
registry slug; `build` joins the two on the Google profile id.

| Saved by | Used for |
|---|---|
| `collect_evidence.py` | Groundwork scans and onboarding form, review count, missed calls, enquiries |
| `map_grid.py` | Scans run from the toolkit, when the file's place ID is the client's |
| `gbp_services.py` | Whether we have access to the profile. Services and towns only when no form has answers |
| `gsc_performance.py` | Search Console queries. It saves the top 8 unless `--top` is raised |
| `keyword_volumes.py` | Monthly searches for the client's own town |
| `data/labels/<slug>.json` | Enquiries already reviewed for Client Success |

`gbp_reviews.py`, `ghl_activity.py` and `onboarding_read.py` files are not read: the evidence file holds the same facts
with ids.

How unclear data is treated:

- Services with no answer on the form are left out, not assumed. Declined ones are kept as declined.
- A saved volume of 0 is unknown, because the script writes 0 when Google gives no figure.
- A failed lookup in a `map_grid` file is unknown, not a miss.
- Enquiries are counted only when every one in the last 28 days has been reviewed.
- A missed call with no text back counts as a fault for 14 days.
- Files saved after `--as-of` are ignored.
- A case made by hand is never replaced. Use `--cases DIR` to build beside it.

Everything left out is listed under `notes` in the output, and in the brief.

The notes file holds what no saved file can tell us. Every field except the profile id is optional:

```json
{
  "gbp_location_id": "locations/123",
  "nation": "England",
  "main_town": "Preston",
  "brand_names": ["Fellside Roofing"],
  "services": [{"name": "Roof repairs", "priority": "main", "aliases": ["roofer"], "value": "high", "capacity": "confirmed"}],
  "zones": [{"name": "Blackpool", "served": false}]
}
```

It also takes `cid`, `groundwork_client_id`, `groundwork_location_id` and `overrides`. A file with the wrong profile id
stops that client. `nation` is needed before a town-level volume request can be planned. `priority` is main, offered or declined; `capacity` is confirmed, unknown or none;
`value` is high, medium, low or unknown. `aliases` are how customers
say the service: without `roofer` there, "roofer preston" matches no confirmed service and cannot be chosen.

## Settings

All defaults and the reason for each are in `config.py`. They are pilot assumptions. `--config` takes a JSON file with
only the keys to change.

## Shadow run checklist (before any release decision)

1. Codex has audited the branch and repeated the tests.
2. Set `VANTIVE_PRIVATE_DIR`. Confirm `git status` stays clean after a run.
3. Run `collect_evidence.py`, then `build`, for two or three clients. Read the notes and fill in the notes files. Check each place ID by eye against the Google profile.
4. Run `portfolio` beside the existing weekly checks for two weekly cycles. Change nothing that clients receive.
5. Compare the engine's counts with `map_grid` by hand for one term per client.
6. Nik reads each brief and marks the anchor and the action right or wrong. Aim: no wrong identity, no invented gain,
   and an anchor Nik accepts.
7. Run the same inputs twice. The second must write nothing and wake nobody.
8. Only then decide about a paid baseline, with a written limit per run and per client.

## Turning it on later (separate release decision)

- **Wake:** pipe `care-items` into `python scripts/wake.py care`. That gate already removes repeats and keeps each issue
  pending until it is acknowledged.
- **Paid collection:** `LiveCollector` always raises. Someone has to write the dispatch, reserving each lookup in
  `ledger.py` before it is sent. Changing `live_enabled` alone does nothing.
- **Client output:** the preview is a draft file. Nothing reads it.

## Switching it off and rolling back

Nothing calls this code, so stopping it means not running it. To remove it, revert its two commits. They add files,
two short pointers in `TOOLKIT.md` and `scripts/README.md`, and extra fields in `collect_evidence.py`. Private output stays in the private folder.
Issues already passed to `wake.py` stay in its own pending list, which this code never touches.
