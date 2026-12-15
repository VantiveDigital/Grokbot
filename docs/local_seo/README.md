# Local SEO engine (offline release candidate)

Decides which searches matter for a client, where to measure them, what to do next and whether it helped.
It reads saved records only. It cannot use the network, spend, send, or write to GHL or Google.

Status: waiting for Codex's independent check. Not scheduled, not deployed, not read by any other script.
See [HANDOVER.md](HANDOVER.md) for the audit trail and [EVIDENCE.md](EVIDENCE.md) for the research.

## Commands

```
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

stdout is JSON. stderr has short redacted messages. `care-items` returns 0 or 1 only.

## Where things live

| What | Where |
|---|---|
| Input | `<VANTIVE_PRIVATE_DIR>/data/local_seo_cases/<slug>/case.json` |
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

There is **no automatic adapter from the toolkit's saved files to a case file yet**. The pilot cases were assembled by a
hand-run converter from read-only exports. See "Not built" in the handover.

## Settings

All defaults and the reason for each are in `config.py`. They are pilot assumptions. `--config` takes a JSON file with
only the keys to change.

## Shadow run checklist (before any release decision)

1. Codex has audited the branch and repeated the tests.
2. Set `VANTIVE_PRIVATE_DIR`. Confirm `git status` stays clean after a run.
3. Build cases for two or three clients. Check each place ID by eye against the Google profile.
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

Nothing calls this code, so stopping it means not running it. To remove it, revert the commit: it only adds files,
apart from two short pointers in `TOOLKIT.md` and `scripts/README.md`. Private output stays in the private folder.
Issues already passed to `wake.py` stay in its own pending list, which this code never touches.
